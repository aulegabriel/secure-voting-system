"""
Application-logic tier: vote casting and result calculation.
"""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Count, F, Max
from django.utils import timezone

from .models import Candidate, Election, User, Vote, VoterParticipation


class VotingError(Exception):
    pass


class AlreadyVoted(VotingError):
    pass


def has_voted(user, election):
    return VoterParticipation.objects.filter(user=user, election=election, has_voted=True).exists()


def validate_selections(election, selections):
    """
    selections: {position_id: candidate_id}. Returns list of (position, candidate).
    Every position must have exactly one candidate that belongs to that position.
    """
    positions = list(election.positions.all())
    if not positions:
        raise VotingError("This election has no positions yet.")
    chosen = []
    for position in positions:
        cand_id = selections.get(position.id) or selections.get(str(position.id))
        if not cand_id:
            raise VotingError(f"Please choose a candidate for {position.position_title}.")
        try:
            candidate = Candidate.objects.get(pk=int(cand_id), position=position, election=election)
        except (Candidate.DoesNotExist, ValueError, TypeError):
            raise VotingError(f"Invalid choice for {position.position_title}.")
        chosen.append((position, candidate))
    return chosen


def cast_ballot(user, election_id, selections):
    """
    Records a full ballot atomically (Section 3.8, item 3).

    1. The participation row is created FIRST inside the transaction. Because of the
       UNIQUE(user, election) constraint, a second or concurrent submission fails here
       with IntegrityError, so a voter can never vote twice.
    2. The anonymous Vote rows are written (no user reference).
    3. If anything fails, the whole transaction rolls back — no partial ballots.
    """
    if not user.is_voter or not user.is_active:
        raise VotingError("Only accredited voters can vote.")

    try:
        with transaction.atomic():
            election = Election.objects.select_for_update().get(pk=election_id)
            if not election.is_open:
                raise VotingError("Voting is not open for this election.")
            chosen = validate_selections(election, selections)
            now = timezone.now()
            try:
                with transaction.atomic():
                    VoterParticipation.objects.create(user=user, election=election, has_voted=True, voted_at=now)
            except IntegrityError:
                raise AlreadyVoted("You have already voted in this election.")
            Vote.objects.bulk_create(
                [Vote(election=election, position=p, candidate=c, cast_at=now) for p, c in chosen]
            )
            # Real-time counting: each chosen candidate's tally goes up by one in the SAME
            # transaction, so the count can never disagree with the stored votes.
            Candidate.objects.filter(pk__in=[c.pk for _, c in chosen]).update(vote_count=F("vote_count") + 1)
    except Election.DoesNotExist:
        raise VotingError("Election not found.")
    return election


def _timeline(election, max_points=40):
    """Ballots cast per time interval (from participation times only: never linked to choices).
    The interval adapts to the length of voting so the chart stays readable."""
    times = list(
        VoterParticipation.objects.filter(election=election, has_voted=True)
        .order_by("voted_at").values_list("voted_at", flat=True)
    )
    if not times:
        return []
    first = timezone.localtime(times[0])
    last = timezone.localtime(times[-1])
    span = max(1, (last - first).total_seconds())
    step = 10
    for step in (10, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 43200, 86400):
        if span / step <= max_points:
            break
    start = first.replace(microsecond=0) - timedelta(seconds=(first.second % step) if step < 60 else first.second)
    if step >= 3600:
        start = start.replace(minute=0)
    buckets = {}
    for t in times:
        idx = int((timezone.localtime(t) - start).total_seconds() // step)
        buckets[idx] = buckets.get(idx, 0) + 1
    fmt = "%H:%M:%S" if step < 60 else ("%H:%M" if step < 86400 else "%d %b")
    out, cumulative = [], 0
    for i in range(max(buckets) + 1):
        cumulative += buckets.get(i, 0)
        out.append({"t": (start + timedelta(seconds=i * step)).strftime(fmt), "n": buckets.get(i, 0), "total": cumulative})
    return out


def election_results(election):
    """Live tally: votes per candidate, percentage per position, turnout, integrity check and timeline."""
    positions = []
    verified = True
    for position in election.positions.all():
        candidates = (
            Candidate.objects.filter(position=position)
            .annotate(recorded=Count("votes"))
            .order_by("-vote_count", "full_name")
        )
        position_total = sum(c.vote_count for c in candidates)
        top = candidates[0].vote_count if candidates and candidates[0].vote_count > 0 else None
        leaders = [c for c in candidates if top is not None and c.vote_count == top]
        rows = []
        for c in candidates:
            if c.vote_count != c.recorded:  # running tally must equal the anonymous vote records
                verified = False
            rows.append({
                "id": c.id,
                "name": c.full_name,
                "photo": c.photo.url if c.photo else "",
                "votes": c.vote_count,
                "percent": round(c.vote_count * 100 / position_total, 1) if position_total else 0.0,
                "leading": top is not None and c.vote_count == top,
            })
        positions.append({
            "id": position.id,
            "title": position.position_title,
            "total_votes": position_total,
            "tie": len(leaders) > 1,
            "candidates": rows,
        })

    eligible = User.objects.filter(role=User.Role.VOTER, is_active=True).count()
    participations = VoterParticipation.objects.filter(election=election, has_voted=True)
    voted = participations.count()
    last = participations.aggregate(last=Max("voted_at"))["last"]
    vote_records = Vote.objects.filter(election=election).count()
    return {
        "election": {
            "id": election.id,
            "title": election.title,
            "status": election.status,
            "status_label": election.get_status_display(),
            "is_open": election.is_open,
        },
        "turnout": {
            "eligible": eligible,
            "voted": voted,
            "percent": round(voted * 100 / eligible, 1) if eligible else 0.0,
        },
        "integrity": {"verified": verified, "vote_records": vote_records},
        "last_vote_at": timezone.localtime(last).strftime("%H:%M:%S") if last else None,
        "timeline": _timeline(election),
        "positions": positions,
        "version": f"{voted}-{vote_records}-{election.status}",
        "updated_at": timezone.localtime().strftime("%H:%M:%S"),
    }
