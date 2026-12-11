"""
Automated tests — useful evidence for Chapter 4 (System Testing).
Run:  python manage.py test voting -v 2
"""
import re
from datetime import timedelta

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import Candidate, Election, Position, User, Vote, VoterParticipation

PW = "Str0ng#Pass2026"


def otp_from_mail():
    return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)


class Base(TestCase):
    def setUp(self):
        cache.clear()  # reset login-failure counters between tests
        self.admin = User.objects.create_superuser(voter_code="ADM1", email="a@x.com", password=PW, full_name="Admin")
        self.voter = User.objects.create_user(voter_code="csc/1", email="v@x.com", password=PW, full_name="Voter One")
        now = timezone.now()
        self.election = Election.objects.create(title="SUG", start_time=now - timedelta(hours=1),
                                                end_time=now + timedelta(hours=1), status=Election.Status.ACTIVE)
        self.pres = Position.objects.create(election=self.election, position_title="President")
        self.sec = Position.objects.create(election=self.election, position_title="Secretary")
        self.a = Candidate.objects.create(election=self.election, position=self.pres, full_name="A")
        self.b = Candidate.objects.create(election=self.election, position=self.pres, full_name="B")
        self.c = Candidate.objects.create(election=self.election, position=self.sec, full_name="C")

    def full_login(self, user, password=PW):
        self.client.post(reverse("login"), {"voter_code": user.voter_code, "password": password})
        return self.client.post(reverse("verify_otp"), {"otp": otp_from_mail()})


class AuthenticationTests(Base):
    def test_password_is_bcrypt_hashed(self):
        self.assertTrue(self.voter.password.startswith("bcrypt"))

    def test_correct_password_sends_otp_but_does_not_log_in(self):
        r = self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": PW})
        self.assertRedirects(r, reverse("verify_otp"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn("_auth_user_id", self.client.session)  # not logged in yet
        self.voter.refresh_from_db()
        self.assertTrue(self.voter.otp_hash.startswith("bcrypt"))  # OTP stored hashed
        self.assertNotIn(otp_from_mail(), self.voter.otp_hash)

    def test_wrong_password_rejected(self):
        r = self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": "wrong"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_valid_otp_logs_in_and_rotates_session(self):
        self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": PW})
        before = self.client.session.session_key
        r = self.client.post(reverse("verify_otp"), {"otp": otp_from_mail()})
        self.assertRedirects(r, reverse("voter:dashboard"))
        self.assertNotEqual(before, self.client.session.session_key)

    def test_otp_cannot_be_reused(self):
        self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": PW})
        code = otp_from_mail()
        self.client.post(reverse("verify_otp"), {"otp": code})
        self.voter.refresh_from_db()
        self.assertIsNone(self.voter.otp_hash)

    def test_expired_otp_rejected(self):
        self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": PW})
        code = otp_from_mail()
        User.objects.filter(pk=self.voter.pk).update(otp_expires_at=timezone.now() - timedelta(seconds=1))
        self.client.post(reverse("verify_otp"), {"otp": code})
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(OTP_MAX_ATTEMPTS=3)
    def test_too_many_wrong_otps_invalidates_code(self):
        self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": PW})
        code = otp_from_mail()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(3):
            self.client.post(reverse("verify_otp"), {"otp": wrong})
        self.client.post(reverse("verify_otp"), {"otp": code})
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(LOGIN_MAX_FAILURES=3)
    def test_lockout_after_repeated_wrong_passwords(self):
        for _ in range(3):
            self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": "bad"})
        self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": PW})
        self.assertEqual(len(mail.outbox), 0)

    def test_suspended_voter_cannot_log_in(self):
        self.voter.is_active = False
        self.voter.save()
        self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": PW})
        self.assertEqual(len(mail.outbox), 0)


class DemoFixedOTPTests(Base):
    @override_settings(DEMO_FIXED_OTP="000000")
    def test_fixed_demo_code_logs_in(self):
        self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": PW})
        self.assertIn("000000", mail.outbox[-1].body)
        r = self.client.post(reverse("verify_otp"), {"otp": "000000"})
        self.assertRedirects(r, reverse("voter:dashboard"))

    @override_settings(DEMO_FIXED_OTP="000000")
    def test_fixed_demo_code_still_needs_correct_password(self):
        self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": "wrong"})
        r = self.client.post(reverse("verify_otp"), {"otp": "000000"})
        self.assertRedirects(r, reverse("login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_codes_are_random_when_demo_setting_is_off(self):
        codes = set()
        for _ in range(3):
            self.client.post(reverse("login"), {"voter_code": "CSC/1", "password": PW})
            codes.add(otp_from_mail())
        self.assertGreater(len(codes), 1)


class AccessControlTests(Base):
    def test_anonymous_redirected_to_login(self):
        r = self.client.get(reverse("voter:dashboard"))
        self.assertEqual(r.status_code, 302)

    def test_voter_cannot_open_admin_pages(self):
        self.full_login(self.voter)
        self.assertEqual(self.client.get(reverse("panel:dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("panel:voters")).status_code, 403)

    def test_admin_cannot_cast_votes(self):
        self.full_login(self.admin)
        self.assertEqual(self.client.get(reverse("voter:ballot", args=[self.election.id])).status_code, 403)

    def test_voter_cannot_see_unpublished_results(self):
        self.full_login(self.voter)
        self.assertEqual(self.client.get(reverse("results", args=[self.election.id])).status_code, 403)


class VotingTests(Base):
    def ballot(self):
        return {f"position_{self.pres.id}": self.a.id, f"position_{self.sec.id}": self.c.id}

    def vote_via_web(self):
        self.client.post(reverse("voter:ballot", args=[self.election.id]), self.ballot())
        return self.client.post(reverse("voter:submit", args=[self.election.id]))

    def test_full_voting_flow(self):
        self.full_login(self.voter)
        r = self.vote_via_web()
        self.assertRedirects(r, reverse("voter:confirmation", args=[self.election.id]))
        self.assertEqual(Vote.objects.count(), 2)
        self.assertTrue(VoterParticipation.objects.get(user=self.voter).has_voted)

    def test_second_vote_blocked(self):
        self.full_login(self.voter)
        self.vote_via_web()
        self.vote_via_web()
        self.assertEqual(Vote.objects.count(), 2)
        r = self.client.get(reverse("voter:ballot", args=[self.election.id]))
        self.assertRedirects(r, reverse("voter:dashboard"))

    def test_service_rejects_duplicate_ballot(self):
        sel = {self.pres.id: self.a.id, self.sec.id: self.c.id}
        services.cast_ballot(self.voter, self.election.id, sel)
        with self.assertRaises(services.AlreadyVoted):
            services.cast_ballot(self.voter, self.election.id, sel)
        self.assertEqual(Vote.objects.count(), 2)

    def test_votes_are_not_linked_to_voter(self):
        field_names = {f.name for f in Vote._meta.get_fields()}
        self.assertNotIn("user", field_names)
        self.assertNotIn("voter", field_names)

    def test_incomplete_ballot_records_nothing(self):
        with self.assertRaises(services.VotingError):
            services.cast_ballot(self.voter, self.election.id, {self.pres.id: self.a.id})
        self.assertEqual(Vote.objects.count(), 0)
        self.assertFalse(VoterParticipation.objects.exists())  # atomic: no partial update

    def test_candidate_from_wrong_position_rejected(self):
        with self.assertRaises(services.VotingError):
            services.cast_ballot(self.voter, self.election.id, {self.pres.id: self.c.id, self.sec.id: self.c.id})
        self.assertEqual(Vote.objects.count(), 0)

    def test_cannot_vote_when_closed(self):
        self.election.status = Election.Status.CLOSED
        self.election.save()
        with self.assertRaises(services.VotingError):
            services.cast_ballot(self.voter, self.election.id, {self.pres.id: self.a.id, self.sec.id: self.c.id})

    def test_cannot_vote_after_end_time(self):
        self.election.end_time = timezone.now() - timedelta(minutes=1)
        self.election.save()
        self.assertFalse(self.election.is_open)


class ResultsTests(Base):
    def test_live_tally_and_turnout(self):
        v2 = User.objects.create_user(voter_code="CSC/2", email="v2@x.com", password=PW, full_name="Two")
        services.cast_ballot(self.voter, self.election.id, {self.pres.id: self.a.id, self.sec.id: self.c.id})
        services.cast_ballot(v2, self.election.id, {self.pres.id: self.a.id, self.sec.id: self.c.id})
        data = services.election_results(self.election)
        pres = next(p for p in data["positions"] if p["title"] == "President")
        self.assertEqual(pres["candidates"][0]["name"], "A")
        self.assertEqual(pres["candidates"][0]["votes"], 2)
        self.assertEqual(pres["candidates"][0]["percent"], 100.0)
        self.assertEqual(data["turnout"]["voted"], 2)
        self.assertEqual(data["turnout"]["eligible"], 2)

    def test_admin_sees_results_json(self):
        self.full_login(self.admin)
        r = self.client.get(reverse("results_data", args=[self.election.id]))
        self.assertEqual(r.status_code, 200)
        self.assertIn("positions", r.json())


class RealTimeCountingTests(Base):
    """Objective (iv): real-time vote counting and result display."""

    def ballot(self, pres):
        return {self.pres.id: pres.id, self.sec.id: self.c.id}

    def test_tally_increments_at_the_moment_the_vote_is_recorded(self):
        services.cast_ballot(self.voter, self.election.id, self.ballot(self.a))
        self.a.refresh_from_db(); self.b.refresh_from_db(); self.c.refresh_from_db()
        self.assertEqual((self.a.vote_count, self.b.vote_count, self.c.vote_count), (1, 0, 1))

    def test_failed_ballot_does_not_change_tally(self):
        services.cast_ballot(self.voter, self.election.id, self.ballot(self.a))
        with self.assertRaises(services.AlreadyVoted):
            services.cast_ballot(self.voter, self.election.id, self.ballot(self.b))
        self.a.refresh_from_db(); self.b.refresh_from_db()
        self.assertEqual((self.a.vote_count, self.b.vote_count), (1, 0))

    def test_tally_always_matches_vote_records(self):
        for i in range(5):
            v = User.objects.create_user(voter_code=f"T/{i}", email=f"t{i}@x.com", password=PW, full_name=f"T{i}")
            services.cast_ballot(v, self.election.id, self.ballot(self.a if i % 2 else self.b))
        data = services.election_results(self.election)
        self.assertTrue(data["integrity"]["verified"])
        self.assertEqual(data["integrity"]["vote_records"], 10)
        pres = next(p for p in data["positions"] if p["title"] == "President")
        self.assertEqual({c["name"]: c["votes"] for c in pres["candidates"]}, {"A": 2, "B": 3})

    def test_tampered_tally_is_detected(self):
        services.cast_ballot(self.voter, self.election.id, self.ballot(self.a))
        Candidate.objects.filter(pk=self.b.pk).update(vote_count=50)  # simulate direct tampering
        self.assertFalse(services.election_results(self.election)["integrity"]["verified"])

    def test_results_feed_changes_immediately_after_a_vote(self):
        self.full_login(self.admin)
        before = self.client.get(reverse("results_data", args=[self.election.id])).json()
        services.cast_ballot(self.voter, self.election.id, self.ballot(self.a))
        after = self.client.get(reverse("results_data", args=[self.election.id])).json()
        self.assertNotEqual(before["version"], after["version"])
        self.assertEqual(after["turnout"]["voted"], before["turnout"]["voted"] + 1)
        self.assertEqual(sum(t["n"] for t in after["timeline"]), 1)
        self.assertIsNotNone(after["last_vote_at"])

