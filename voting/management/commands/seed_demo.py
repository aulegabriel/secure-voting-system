"""
python manage.py seed_demo

Creates an administrator, 10 voters and a sample Students' Union election
(President, Vice President, General Secretary) so the system can be demonstrated immediately.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from voting.models import Candidate, Election, Position, User

ADMIN = ("ADMIN001", "Election Administrator", "admin@evoting.local", "Admin#2026vote")
VOTER_PASSWORD = "Voter#2026pass"
VOTERS = [
    ("CSC/2021/001", "Aondona Terver"), ("CSC/2021/002", "Ngozi Eze"), ("CSC/2021/003", "Musa Abdullahi"),
    ("CSC/2021/004", "Funmilayo Adeyemi"), ("CSC/2021/005", "Msughter Iorliam"), ("CSC/2021/006", "Chiamaka Obi"),
    ("CSC/2021/007", "Ibrahim Sani"), ("CSC/2021/008", "Doosuur Akaa"), ("CSC/2021/009", "Tunde Bakare"),
    ("CSC/2021/010", "Blessing Okon"),
]
BALLOT = {
    "President": [
        ("Terhemba Ushie", "Better hostel water supply, a 24-hour reading room and transparent union accounts."),
        ("Amina Bello", "Student welfare first: shuttle buses, affordable cafeteria meals and regular town halls."),
        ("Chinedu Nwosu", "Digital union: online complaints portal and monthly published budget reports."),
    ],
    "Vice President": [
        ("Mnena Agber", "Stronger faculty representation and a mentorship programme for new students."),
        ("Yusuf Garba", "Sports and cultural week revival with sponsorship from alumni."),
    ],
    "General Secretary": [
        ("Esther Ochigbo", "Accurate minutes, open records and quick feedback on every student petition."),
        ("Samuel Iorhemen", "A union newsletter and a WhatsApp broadcast for every announcement."),
    ],
}


class Command(BaseCommand):
    help = "Load demo administrator, voters and a sample election"

    def add_arguments(self, parser):
        parser.add_argument("--open", action="store_true", help="Open the sample election immediately")
        parser.add_argument("--no-admin", action="store_true", help="Skip the demo admin (use createsuperuser instead)")

    @transaction.atomic
    def handle(self, *args, **opts):
        code, name, email, pw = ADMIN
        if not opts["no_admin"] and not User.objects.filter(voter_code=code).exists():
            User.objects.create_superuser(voter_code=code, email=email, password=pw, full_name=name)
            self.stdout.write(self.style.SUCCESS(f"Admin  {code} / {pw}"))

        for i, (vcode, vname) in enumerate(VOTERS, start=1):
            if not User.objects.filter(voter_code=vcode).exists():
                User.objects.create_user(voter_code=vcode, email=f"voter{i}@evoting.local",
                                         password=VOTER_PASSWORD, full_name=vname)
        self.stdout.write(self.style.SUCCESS(f"Voters CSC/2021/001 … CSC/2021/010 / {VOTER_PASSWORD}"))

        title = "Students' Union Executive Election 2026"
        election = Election.objects.filter(title=title).first()
        if not election:
            now = timezone.now()
            election = Election.objects.create(
                title=title,
                description="Election of the Students' Union executive council for the 2026/2027 session.",
                start_time=now - timedelta(minutes=5),
                end_time=now + timedelta(days=2),
            )
            for order, (pos_title, cands) in enumerate(BALLOT.items(), start=1):
                pos = Position.objects.create(election=election, position_title=pos_title, order=order)
                for cname, manifesto in cands:
                    Candidate.objects.create(election=election, position=pos, full_name=cname, manifesto=manifesto)
            self.stdout.write(self.style.SUCCESS(f"Election '{title}' created"))

        if opts["open"] and election.status != Election.Status.ACTIVE:
            election.status = Election.Status.ACTIVE
            election.save(update_fields=["status"])
            self.stdout.write(self.style.SUCCESS("Election opened for voting"))
