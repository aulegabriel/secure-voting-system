"""
Application-logic tier: vote casting and result calculation.
"""
from django.db import IntegrityError, transaction
from django.db.models import Count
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
    except Election.DoesNotExist:
        raise VotingError("Election not found.")
    return election


def election_results(election):
    """Live tally: votes per candidate, percentage per position, overall turnout."""
    positions = []
    for position in election.positions.all():
        candidates = (
            Candidate.objects.filter(position=position)
            .annotate(total=Count("votes"))
            .order_by("-total", "full_name")
        )
        position_total = sum(c.total for c in candidates)
        top = candidates[0].total if candidates and candidates[0].total > 0 else None
        leaders = [c for c in candidates if top is not None and c.total == top]
        rows = []
        for c in candidates:
            rows.append({
                "id": c.id,
                "name": c.full_name,
                "photo": c.photo.url if c.photo else "",
                "votes": c.total,
                "percent": round(c.total * 100 / position_total, 1) if position_total else 0.0,
                "leading": top is not None and c.total == top,
            })
        positions.append({
            "id": position.id,
            "title": position.position_title,
            "total_votes": position_total,
            "tie": len(leaders) > 1,
            "candidates": rows,
        })

    eligible = User.objects.filter(role=User.Role.VOTER, is_active=True).count()
    voted = VoterParticipation.objects.filter(election=election, has_voted=True).count()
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
        "positions": positions,
        "updated_at": timezone.localtime().strftime("%H:%M:%S"),
    }
