"""
Data tier — mirrors the tables in Chapter 3, Section 3.7.4 (Tables 3.2 – 3.7).

Ballot secrecy (Section 3.5.1, item 4): `VoterParticipation` records WHO voted,
`Vote` records WHAT was chosen. The Vote table has no link to the user.
"""
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils import timezone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, voter_code, email, password, **extra):
        if not voter_code:
            raise ValueError("A voter code (Matric No / Staff ID) is required")
        if not email:
            raise ValueError("An e-mail address is required for OTP delivery")
        user = self.model(voter_code=voter_code.strip().upper(), email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, voter_code, email, password=None, **extra):
        extra.setdefault("role", User.Role.VOTER)
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create(voter_code, email, password, **extra)

    def create_superuser(self, voter_code, email, password=None, **extra):
        extra.update(role=User.Role.ADMIN, is_staff=True, is_superuser=True)
        extra.setdefault("full_name", "System Administrator")
        return self._create(voter_code, email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """Table 3.2 — users (administrators and registered voters)."""

    class Role(models.TextChoices):
        ADMIN = "admin", "Administrator"
        VOTER = "voter", "Voter"

    voter_code = models.CharField("Voter ID (Matric No / Staff ID)", max_length=30, unique=True)
    full_name = models.CharField(max_length=100)
    email = models.EmailField(max_length=120, unique=True)
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.VOTER)
    # password -> inherited `password` field, stored as a bcrypt hash
    otp_hash = models.CharField(max_length=255, blank=True, null=True)
    otp_expires_at = models.DateTimeField(blank=True, null=True)
    otp_attempts = models.PositiveSmallIntegerField(default=0)
    otp_sent_at = models.DateTimeField(blank=True, null=True)

    is_active = models.BooleanField("Accredited / active", default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "voter_code"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["email"]

    class Meta:
        db_table = "users"
        ordering = ["voter_code"]

    def __str__(self):
        return f"{self.voter_code} — {self.full_name}"

    @property
    def is_admin(self):
        return self.role == self.Role.ADMIN

    @property
    def is_voter(self):
        return self.role == self.Role.VOTER

    def save(self, *args, **kwargs):
        self.voter_code = (self.voter_code or "").strip().upper()
        if self.email:
            self.email = self.email.strip().lower()
        if self.role == self.Role.ADMIN:
            self.is_staff = True
        super().save(*args, **kwargs)


class Election(models.Model):
    """Table 3.3 — elections."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        CLOSED = "closed", "Closed"

    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    results_public = models.BooleanField(
        "Show results to voters", default=False,
        help_text="Administrators always see live results. Tick to let voters see them too.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "elections"
        ordering = ["-start_time"]

    def __str__(self):
        return self.title

    @property
    def is_open(self):
        """Voting is allowed only when the admin has opened it AND we are inside the time window."""
        now = timezone.now()
        return self.status == self.Status.ACTIVE and self.start_time <= now <= self.end_time

    @property
    def window_state(self):
        now = timezone.now()
        if now < self.start_time:
            return "not_started"
        if now > self.end_time:
            return "ended"
        return "in_window"

    @property
    def is_editable(self):
        """Positions and candidates can only be changed before voting starts."""
        return self.status == self.Status.PENDING


class Position(models.Model):
    """Table 3.4 — positions (contested offices)."""

    election = models.ForeignKey(Election, on_delete=models.CASCADE, related_name="positions")
    position_title = models.CharField(max_length=100)
    order = models.PositiveSmallIntegerField(default=0, help_text="Display order on the ballot")

    class Meta:
        db_table = "positions"
        ordering = ["order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["election", "position_title"], name="unique_position_per_election")
        ]

    def __str__(self):
        return f"{self.position_title} ({self.election})"


class Candidate(models.Model):
    """Table 3.5 — candidates."""

    election = models.ForeignKey(Election, on_delete=models.CASCADE, related_name="candidates")
    position = models.ForeignKey(Position, on_delete=models.CASCADE, related_name="candidates")
    full_name = models.CharField(max_length=100)
    manifesto = models.TextField(blank=True, null=True)
    photo = models.ImageField(upload_to="candidates/", blank=True, null=True)
    # Running tally, incremented in the same transaction that records each vote (Section 3.5.1, item 5)
    vote_count = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        db_table = "candidates"
        ordering = ["full_name"]

    def __str__(self):
        return f"{self.full_name} — {self.position.position_title}"

    def save(self, *args, **kwargs):
        self.election_id = self.position.election_id  # keep election consistent with position
        super().save(*args, **kwargs)


class VoterParticipation(models.Model):
    """Table 3.6 — voter_participation. UNIQUE(user, election) is the database-level one-vote lock."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="participations")
    election = models.ForeignKey(Election, on_delete=models.CASCADE, related_name="participations")
    has_voted = models.BooleanField(default=False)
    voted_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        db_table = "voter_participation"
        constraints = [
            models.UniqueConstraint(fields=["user", "election"], name="one_participation_per_voter_per_election")
        ]

    def __str__(self):
        return f"{self.user.voter_code} in {self.election} ({'voted' if self.has_voted else 'not voted'})"


class Vote(models.Model):
    """Table 3.7 — votes. Deliberately has NO user field: votes are anonymous."""

    election = models.ForeignKey(Election, on_delete=models.CASCADE, related_name="votes")
    position = models.ForeignKey(Position, on_delete=models.CASCADE, related_name="votes")
    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name="votes")
    cast_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "votes"
        indexes = [models.Index(fields=["election", "position", "candidate"])]

    def __str__(self):
        return f"Vote #{self.pk} for {self.candidate.full_name}"
