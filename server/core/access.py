"""Who can see and change what. Every API call goes through these checks."""
from django.db.models import Q

from .models import Config, Record, Team, User


def settings_row():
    return Config.objects.get_or_create(key="main")[0]


def team_member_ids(user):
    """Users this person manages (their teams' members), plus themselves."""
    ids = set(User.objects.filter(teams__in=Team.objects.filter(managers=user)).values_list("id", flat=True))
    ids.add(user.id)
    return ids


def lead_scope(user):
    """Q filter for the leads this user may see."""
    if user.is_admin_role:
        return Q()
    unassigned = Q(owner__isnull=True) if settings_row().reps_see_unassigned or user.is_manager_role else Q(pk__in=[])
    if user.role == User.Role.MANAGER:
        return Q(owner_id__in=team_member_ids(user)) | unassigned
    return Q(owner=user) | unassigned


def visible_lead_ids(user):
    return set(Record.objects.filter(Q(collection="leads") & lead_scope(user)).values_list("rid", flat=True))


def visible(user, collection):
    qs = Record.objects.filter(collection=collection)
    if collection == "leads":
        return qs.filter(lead_scope(user))
    if collection in ("tasks", "activities"):
        if user.is_admin_role:
            return qs
        return qs.filter(lead_id__in=visible_lead_ids(user))
    return qs  # Lead Groups are shared with everyone


def owner_allowed(user, owner):
    """May this user give a lead to `owner` (a User or None)?"""
    if user.is_admin_role or owner is None or owner == user:
        return True
    if user.role == User.Role.MANAGER:
        return owner.id in team_member_ids(user)
    return False


def can_write(user, collection, existing, new_owner=None, lead_id=""):
    """existing: the Record being replaced, or None for a new one."""
    if user.role == User.Role.VIEWER and not user.is_superuser:
        return False, "View-only users can't make changes."
    if collection == "leads":
        if existing and not visible(user, "leads").filter(pk=existing.pk).exists():
            return False, "You don't have access to this lead."
        if not owner_allowed(user, new_owner):
            return False, "You can't assign leads to that person."
        return True, ""
    if collection in ("tasks", "activities"):
        if lead_id and not user.is_admin_role and lead_id not in visible_lead_ids(user):
            return False, "You don't have access to that lead."
        return True, ""
    if collection == "views":
        if existing and existing.created_by_id not in (None, user.id) and not user.is_manager_role:
            return False, "Only the person who made this Lead Group, a manager or an admin can change it."
        return True, ""
    return False, "Unknown collection."


def can_delete(user, collection, existing):
    if user.role == User.Role.VIEWER and not user.is_superuser:
        return False, "View-only users can't delete."
    if collection == "leads":
        if not user.is_manager_role:
            return False, "Only managers and admins can delete leads."
        if not visible(user, "leads").filter(pk=existing.pk).exists():
            return False, "You don't have access to this lead."
        return True, ""
    if collection in ("tasks", "activities"):
        if user.is_manager_role or existing.created_by_id in (None, user.id):
            return True, ""
        return False, "You can only delete entries you created."
    if collection == "views":
        if user.is_manager_role or existing.created_by_id in (None, user.id):
            return True, ""
        return False, "Only the person who made this Lead Group, a manager or an admin can delete it."
    return False, "Unknown collection."
