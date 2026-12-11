"""Administrator dashboard: elections, positions, candidates, voters, results."""
import csv

from django.contrib import messages
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from .decorators import admin_required
from .forms import CandidateForm, ElectionForm, PositionForm, VoterForm, VoterImportForm
from .models import Candidate, Election, Position, User, Vote, VoterParticipation


@admin_required
def dashboard(request):
    voters = User.objects.filter(role=User.Role.VOTER)
    ctx = {
        "total_voters": voters.count(),
        "accredited": voters.filter(is_active=True).count(),
        "elections": Election.objects.annotate(
            n_positions=Count("positions", distinct=True),
            n_candidates=Count("candidates", distinct=True),
            n_voted=Count("participations", filter=Q(participations__has_voted=True), distinct=True),
        ),
        "active_count": Election.objects.filter(status=Election.Status.ACTIVE).count(),
        "total_votes": VoterParticipation.objects.filter(has_voted=True).count(),
    }
    return render(request, "panel/dashboard.html", ctx)


# ------------------------------------------------------------------ Elections

@admin_required
@require_http_methods(["GET", "POST"])
def election_create(request):
    form = ElectionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        election = form.save()
        messages.success(request, "Election created. Now add positions and candidates.")
        return redirect("panel:election_detail", pk=election.pk)
    return render(request, "panel/form.html", {"form": form, "title": "New election", "back": "panel:dashboard"})


@admin_required
@require_http_methods(["GET", "POST"])
def election_edit(request, pk):
    election = get_object_or_404(Election, pk=pk)
    form = ElectionForm(request.POST or None, instance=election)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Election updated.")
        return redirect("panel:election_detail", pk=pk)
    return render(request, "panel/form.html", {"form": form, "title": f"Edit: {election.title}", "election": election})


@admin_required
def election_detail(request, pk):
    election = get_object_or_404(Election, pk=pk)
    positions = election.positions.prefetch_related("candidates")
    return render(request, "panel/election_detail.html", {
        "election": election,
        "positions": positions,
        "voted": election.participations.filter(has_voted=True).count(),
        "eligible": User.objects.filter(role=User.Role.VOTER, is_active=True).count(),
    })


@admin_required
@require_POST
def election_status(request, pk):
    """Open / close / reopen voting. Opening requires every position to have a candidate."""
    election = get_object_or_404(Election, pk=pk)
    action = request.POST.get("action")
    if action == "open":
        positions = election.positions.annotate(n=Count("candidates"))
        if not positions:
            messages.error(request, "Add at least one position before opening the election.")
        elif any(p.n == 0 for p in positions):
            messages.error(request, "Every position needs at least one candidate before opening.")
        elif timezone.now() > election.end_time:
            messages.error(request, "The end time has passed. Edit the schedule first.")
        else:
            election.status = Election.Status.ACTIVE
            election.save(update_fields=["status"])
            if timezone.now() < election.start_time:
                messages.success(request, f"Election opened. Ballots become available at {timezone.localtime(election.start_time):%d %b %Y, %H:%M}.")
            else:
                messages.success(request, "Election opened. Voters can now cast ballots.")
    elif action == "close":
        election.status = Election.Status.CLOSED
        election.save(update_fields=["status"])
        messages.success(request, "Election closed. No more votes will be accepted.")
    elif action == "publish":
        election.results_public = not election.results_public
        election.save(update_fields=["results_public"])
        messages.success(request, "Results are now visible to voters." if election.results_public
                         else "Results hidden from voters.")
    return redirect("panel:election_detail", pk=pk)


@admin_required
@require_POST
def election_delete(request, pk):
    election = get_object_or_404(Election, pk=pk)
    if election.participations.exists():
        messages.error(request, "This election already has votes and cannot be deleted.")
        return redirect("panel:election_detail", pk=pk)
    election.delete()
    messages.success(request, "Election deleted.")
    return redirect("panel:dashboard")


def _must_be_editable(request, election):
    if not election.is_editable:
        messages.error(request, "Positions and candidates are locked once an election has been opened.")
        return redirect("panel:election_detail", pk=election.pk)
    return None


# ------------------------------------------------------------------ Positions

@admin_required
@require_http_methods(["GET", "POST"])
def position_form(request, election_pk, pk=None):
    election = get_object_or_404(Election, pk=election_pk)
    locked = _must_be_editable(request, election)
    if locked:
        return locked
    instance = get_object_or_404(Position, pk=pk, election=election) if pk else None
    form = PositionForm(request.POST or None, instance=instance, election=election,
                        initial=None if instance else {"order": election.positions.count() + 1})
    if request.method == "POST" and form.is_valid():
        pos = form.save(commit=False)
        pos.election = election
        pos.save()
        messages.success(request, f"Position '{pos.position_title}' saved.")
        return redirect("panel:election_detail", pk=election.pk)
    return render(request, "panel/form.html", {
        "form": form, "election": election,
        "title": "Edit position" if instance else f"Add position — {election.title}",
    })


@admin_required
@require_POST
def position_delete(request, election_pk, pk):
    election = get_object_or_404(Election, pk=election_pk)
    locked = _must_be_editable(request, election)
    if locked:
        return locked
    get_object_or_404(Position, pk=pk, election=election).delete()
    messages.success(request, "Position deleted.")
    return redirect("panel:election_detail", pk=election.pk)


# ------------------------------------------------------------------ Candidates

@admin_required
@require_http_methods(["GET", "POST"])
def candidate_form(request, election_pk, pk=None):
    election = get_object_or_404(Election, pk=election_pk)
    locked = _must_be_editable(request, election)
    if locked:
        return locked
    instance = get_object_or_404(Candidate, pk=pk, election=election) if pk else None
    initial = {}
    if not instance and request.GET.get("position"):
        initial["position"] = request.GET["position"]
    form = CandidateForm(request.POST or None, request.FILES or None, instance=instance,
                         election=election, initial=initial)
    if request.method == "POST" and form.is_valid():
        cand = form.save()
        messages.success(request, f"Candidate '{cand.full_name}' saved.")
        return redirect("panel:election_detail", pk=election.pk)
    return render(request, "panel/form.html", {
        "form": form, "election": election, "multipart": True,
        "title": "Edit candidate" if instance else f"Add candidate — {election.title}",
    })


@admin_required
@require_POST
def candidate_delete(request, election_pk, pk):
    election = get_object_or_404(Election, pk=election_pk)
    locked = _must_be_editable(request, election)
    if locked:
        return locked
    get_object_or_404(Candidate, pk=pk, election=election).delete()
    messages.success(request, "Candidate deleted.")
    return redirect("panel:election_detail", pk=election.pk)


# ------------------------------------------------------------------ Voters

@admin_required
def voter_list(request):
    q = request.GET.get("q", "").strip()
    voters = User.objects.filter(role=User.Role.VOTER)
    if q:
        voters = voters.filter(Q(voter_code__icontains=q) | Q(full_name__icontains=q) | Q(email__icontains=q))
    page = Paginator(voters.order_by("voter_code"), 25).get_page(request.GET.get("page"))
    return render(request, "panel/voter_list.html", {"page": page, "q": q})


@admin_required
@require_http_methods(["GET", "POST"])
def voter_form(request, pk=None):
    instance = get_object_or_404(User, pk=pk, role=User.Role.VOTER) if pk else None
    form = VoterForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        voter = form.save()
        messages.success(request, f"Voter {voter.voter_code} saved.")
        return redirect("panel:voters")
    return render(request, "panel/form.html", {
        "form": form, "title": "Edit voter" if instance else "Register voter", "back": "panel:voters",
    })


@admin_required
@require_POST
def voter_toggle(request, pk):
    voter = get_object_or_404(User, pk=pk, role=User.Role.VOTER)
    voter.is_active = not voter.is_active
    voter.save(update_fields=["is_active"])
    messages.success(request, f"{voter.voter_code} is now {'accredited' if voter.is_active else 'suspended'}.")
    return redirect(request.POST.get("next") or "panel:voters")


@admin_required
@require_http_methods(["GET", "POST"])
def voter_import(request):
    form = VoterImportForm(request.POST or None, request.FILES or None)
    report = None
    if request.method == "POST" and form.is_valid():
        created, errors = 0, []
        for i, row in enumerate(form.cleaned_data["file"], start=2):
            code = row.get("voter_code", "").upper()
            email = row.get("email", "").lower()
            if not code or not email or not row.get("full_name") or not row.get("password"):
                errors.append(f"Row {i}: missing value")
                continue
            if User.objects.filter(Q(voter_code=code) | Q(email=email)).exists():
                errors.append(f"Row {i}: {code} or {email} already registered")
                continue
            try:
                validate_password(row["password"])
            except ValidationError as exc:
                errors.append(f"Row {i}: {code} weak password ({' '.join(exc.messages)})")
                continue
            with transaction.atomic():
                User.objects.create_user(voter_code=code, email=email, password=row["password"],
                                         full_name=row["full_name"])
            created += 1
        report = {"created": created, "errors": errors}
        if created:
            messages.success(request, f"{created} voter(s) registered.")
    return render(request, "panel/voter_import.html", {"form": form, "report": report})


@admin_required
def turnout_csv(request, pk):
    """Who has / hasn't voted (participation only — never which candidate)."""
    election = get_object_or_404(Election, pk=pk)
    voted = set(election.participations.filter(has_voted=True).values_list("user_id", flat=True))
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="turnout-election-{election.pk}.csv"'
    w = csv.writer(resp)
    w.writerow(["voter_code", "full_name", "has_voted"])
    for v in User.objects.filter(role=User.Role.VOTER, is_active=True).order_by("voter_code"):
        w.writerow([v.voter_code, v.full_name, "yes" if v.pk in voted else "no"])
    return resp


@admin_required
def results_csv(request, pk):
    election = get_object_or_404(Election, pk=pk)
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="results-election-{election.pk}.csv"'
    w = csv.writer(resp)
    w.writerow(["position", "candidate", "votes"])
    for c in Candidate.objects.filter(election=election).annotate(n=Count("votes")).order_by("position__order", "-n"):
        w.writerow([c.position.position_title, c.full_name, c.n])
    w.writerow([])
    w.writerow(["total ballots", election.participations.filter(has_voted=True).count()])
    w.writerow(["total vote records", Vote.objects.filter(election=election).count()])
    return resp
