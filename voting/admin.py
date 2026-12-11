from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Candidate, Election, Position, User, Vote, VoterParticipation


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ["voter_code"]
    list_display = ["voter_code", "full_name", "email", "role", "is_active"]
    list_filter = ["role", "is_active"]
    search_fields = ["voter_code", "full_name", "email"]
    readonly_fields = ["otp_hash", "otp_expires_at", "otp_sent_at", "last_login", "date_joined"]
    fieldsets = (
        (None, {"fields": ("voter_code", "password")}),
        ("Profile", {"fields": ("full_name", "email", "role")}),
        ("Access", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("OTP (read-only)", {"fields": ("otp_hash", "otp_expires_at", "otp_sent_at")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",),
                             "fields": ("voter_code", "full_name", "email", "role", "password1", "password2")}),)


class PositionInline(admin.TabularInline):
    model = Position
    extra = 0


@admin.register(Election)
class ElectionAdmin(admin.ModelAdmin):
    list_display = ["title", "status", "start_time", "end_time", "results_public"]
    inlines = [PositionInline]


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = ["full_name", "position", "election"]
    list_filter = ["election"]


@admin.register(VoterParticipation)
class ParticipationAdmin(admin.ModelAdmin):
    list_display = ["user", "election", "has_voted", "voted_at"]
    list_filter = ["election", "has_voted"]

    def has_change_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False


@admin.register(Vote)
class VoteAdmin(admin.ModelAdmin):
    """Votes are read-only so nobody can alter the tally through the admin."""
    list_display = ["id", "election", "position", "candidate", "cast_at"]
    list_filter = ["election", "position"]

    def has_change_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
