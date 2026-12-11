"""Voter side: dashboard -> ballot -> review -> submit -> confirmation; results."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import OperationalError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from . import services
from .decorators import voter_required
from .models import Election, VoterParticipation

BALLOT_KEY = "ballot_draft"


@voter_required
def dashboard(request):
    elections = Election.objects.exclude(status=Election.Status.PENDING).prefetch_related("positions")
    voted_ids = set(
        VoterParticipation.objects.filter(user=request.user, has_voted=True).values_list("election_id", flat=True)
    )
    rows = [{"election": e, "voted": e.id in voted_ids} for e in elections]
    return render(request, "voter/dashboard.html", {"rows": rows})


def _guard(request, election):
    """Common checks before showing or accepting a ballot."""
    if services.has_voted(request.user, election):
        messages.warning(request, "You have already voted in this election. Each voter can vote only once.")
        return redirect("voter:dashboard")
    if not election.is_open:
        messages.error(request, "Voting is not open for this election.")
        return redirect("voter:dashboard")
    return None


@voter_required
@require_http_methods(["GET", "POST"])
def ballot(request, election_id):
    election = get_object_or_404(Election, pk=election_id)
    blocked = _guard(request, election)
    if blocked:
        return blocked

    positions = election.positions.prefetch_related("candidates")
    drafts = request.session.get(BALLOT_KEY, {})
    selected = {int(k): int(v) for k, v in drafts.get(str(election.id), {}).items()}

    if request.method == "POST":
        selections = {p.id: request.POST.get(f"position_{p.id}") for p in positions}
        try:
            services.validate_selections(election, selections)
        except services.VotingError as exc:
            messages.error(request, str(exc))
            selected = {k: int(v) for k, v in selections.items() if v and str(v).isdigit()}
        else:
            drafts[str(election.id)] = {str(k): str(v) for k, v in selections.items()}
            request.session[BALLOT_KEY] = drafts
            return redirect("voter:review", election_id=election.id)

    return render(request, "voter/ballot.html", {"election": election, "positions": positions, "selected": selected})


@voter_required
def review(request, election_id):
    election = get_object_or_404(Election, pk=election_id)
    blocked = _guard(request, election)
    if blocked:
        return blocked
    draft = request.session.get(BALLOT_KEY, {}).get(str(election.id))
    if not draft:
        return redirect("voter:ballot", election_id=election.id)
    try:
        chosen = services.validate_selections(election, draft)
    except services.VotingError as exc:
        messages.error(request, str(exc))
        return redirect("voter:ballot", election_id=election.id)
    return render(request, "voter/review.html", {"election": election, "chosen": chosen})


@voter_required
@require_POST
def submit(request, election_id):
    election = get_object_or_404(Election, pk=election_id)
    drafts = request.session.get(BALLOT_KEY, {})
    draft = drafts.get(str(election.id))
    if not draft:
        if services.has_voted(request.user, election):
            messages.warning(request, "Your ballot was already recorded.")
            return redirect("voter:dashboard")
        return redirect("voter:ballot", election_id=election.id)
    try:
        services.cast_ballot(request.user, election.id, draft)
    except services.AlreadyVoted as exc:
        messages.warning(request, str(exc))
        return redirect("voter:dashboard")
    except services.VotingError as exc:
        messages.error(request, str(exc))
        return redirect("voter:dashboard")
    except OperationalError:
        # Database busy (e.g. many voters submitting at once). Nothing was saved; ask to retry.
        drafts = request.session.get(BALLOT_KEY, {})
        drafts[str(election.id)] = draft
        request.session[BALLOT_KEY] = drafts
        messages.warning(request, "The server is busy. Your vote was NOT recorded yet — please press Submit again.")
        return redirect("voter:review", election_id=election.id)
    drafts.pop(str(election.id), None)
    request.session[BALLOT_KEY] = drafts
    return redirect("voter:confirmation", election_id=election.id)


@voter_required
def confirmation(request, election_id):
    election = get_object_or_404(Election, pk=election_id)
    part = VoterParticipation.objects.filter(user=request.user, election=election, has_voted=True).first()
    if not part:
        return redirect("voter:dashboard")
    return render(request, "voter/confirmation.html", {"election": election, "participation": part})


# ------------------------------------------------------------------ Results (voters + admins)

def _can_view_results(user, election):
    return user.is_admin or (election.results_public and election.status != Election.Status.PENDING)


@login_required
def results(request, election_id):
    election = get_object_or_404(Election, pk=election_id)
    if not _can_view_results(request.user, election):
        raise PermissionDenied("Results for this election have not been published.")
    data = services.election_results(election)
    display = request.GET.get("display") == "1"  # full-screen mode for a projector or TV
    return render(request, "results/results.html", {"election": election, "data": data, "display": display})


@login_required
def results_data(request, election_id):
    """JSON feed polled every few seconds by the results page (real-time display)."""
    election = get_object_or_404(Election, pk=election_id)
    if not _can_view_results(request.user, election):
        raise PermissionDenied
    return JsonResponse(services.election_results(election))
