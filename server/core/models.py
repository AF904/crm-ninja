from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """A CRM Ninja user. The role decides what they can see and change."""

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"          # everything, including billing and other admins
        ADMIN = "admin", "Admin"          # everything except removing the owner
        MANAGER = "manager", "Manager"    # their team's leads, can delete leads, no settings
        REP = "rep", "Sales rep"          # own + unassigned leads, no deletes, no settings
        VIEWER = "viewer", "View only"    # read only

    name = models.CharField(max_length=150, blank=True)
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.REP)
    prefs = models.JSONField(default=dict, blank=True, help_text="Personal screen settings, e.g. Leads table columns.")
    perms = models.JSONField(default=list, blank=True, help_text="Admin areas this person may open (Owners and Admins have all).")

    def __str__(self):
        return self.name or self.get_username()

    @property
    def display_name(self):
        return self.name or self.get_full_name() or self.get_username()

    @property
    def is_admin_role(self):
        return self.role in (self.Role.OWNER, self.Role.ADMIN) or self.is_superuser

    @property
    def is_manager_role(self):
        return self.is_admin_role or self.role == self.Role.MANAGER

    def has_area(self, area):
        """May this person open an Admin area (see ADMIN_AREAS)?"""
        return self.is_admin_role or area in (self.perms or [])

    @property
    def areas(self):
        return [a for a, _ in ADMIN_AREAS if self.has_area(a)]


# Parts of the Admin screen. Owners and Admins see all of them; anyone else
# can be given some of them on the Users page.
ADMIN_AREAS = [
    ("users", "Users & teams"),
    ("audit", "Audit log"),
    ("records", "Raw records"),
    ("settings", "CRM settings"),
    ("email", "Email (all mailboxes, campaigns, messages, suppressions)"),
    ("phone", "Phone setup (providers, numbers, phone settings, Do Not Call)"),
    ("calls", "All calls, texts and recordings"),
    ("dialer", "Dialer campaigns and live monitor"),
]


class Team(models.Model):
    name = models.CharField(max_length=120, unique=True)
    managers = models.ManyToManyField(User, related_name="managed_teams", blank=True)
    members = models.ManyToManyField(User, related_name="teams", blank=True)

    def __str__(self):
        return self.name


class Record(models.Model):
    """One CRM document (lead, task, activity or Lead Group), stored as JSON.

    owner and lead_id are copied out of the JSON so permissions can be
    checked with database queries."""

    COLLECTIONS = [("leads", "Lead"), ("tasks", "Task"), ("activities", "Activity"), ("views", "Lead Group")]
    collection = models.CharField(max_length=20, choices=COLLECTIONS, db_index=True)
    rid = models.CharField(max_length=80)
    data = models.JSONField(default=dict)
    # Leads only: a summary of the lead's timeline kept by the server (core/summary.py), so the page doesn't
    # have to download every activity: {"call": ms, "email": ms, "open": ms, "n": count}.
    meta = models.JSONField(default=dict, blank=True)
    owner = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    lead_id = models.CharField(max_length=80, blank=True, db_index=True)
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("collection", "rid")]
        indexes = [models.Index(fields=["collection", "owner"]), models.Index(fields=["collection", "updated_at"])]

    def __str__(self):
        return f"{self.collection}/{self.rid} {self.data.get('name') or self.data.get('text') or ''}"[:120]


class Gone(models.Model):
    """A record that was deleted, kept for a while so pages that already have it are told to drop it
    (instead of downloading the whole list again). Written by core/signals.py."""

    collection = models.CharField(max_length=20)
    rid = models.CharField(max_length=80)
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["collection", "at"])]


class Config(models.Model):
    """Organisation settings: stages, custom fields, contact fields, access options."""

    key = models.CharField(max_length=20, unique=True, default="main")
    data = models.JSONField(default=dict)
    reps_see_unassigned = models.BooleanField(
        default=True, help_text="Sales reps can see and claim leads that have no owner.")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return "CRM settings"


class AuditLog(models.Model):
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=12)
    collection = models.CharField(max_length=20)
    rid = models.CharField(max_length=80)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["-at"]

    def __str__(self):
        return f"{self.at:%Y-%m-%d %H:%M} {self.user} {self.action} {self.collection}/{self.rid}"
