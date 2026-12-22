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


RANK = {"viewer": 0, "rep": 1, "manager": 2, "admin": 3, "owner": 3}
NEED = {"": 0, "everyone": 0, "manager": 2, "admin": 3}


def rank(user):
    return 3 if user.is_superuser else RANK.get(user.role, 0)


def field_rules():
    """{'lead': {key: (view_rank, edit_rank)}, 'contact': {...}} from the settings."""
    data = settings_row().data or {}
    out = {}
    for kind, key in (("lead", "fields"), ("contact", "contactFields")):
        out[kind] = {}
        for f in data.get(key) or []:
            v = NEED.get(f.get("view") or "", 0)
            e = max(v, NEED.get(f.get("edit") or "", 0))
            out[kind][f.get("k")] = (v, e)
    return out


def hides_any(user, rules):
    """Does this user have any custom field (lead or contact) they may not see?"""
    r = rank(user)
    return any(r < v for kind in ("lead", "contact") for (v, _) in rules[kind].values())


def strip_hidden(user, data, rules=None):
    """Remove custom field values this user isn't allowed to see."""
    rules = rules or field_rules()
    r = rank(user)
    lead_hide = {k for k, (v, _) in rules["lead"].items() if r < v}
    con_hide = {k for k, (v, _) in rules["contact"].items() if r < v}
    if not lead_hide and not con_hide:
        return data
    d = dict(data)
    if lead_hide and isinstance(d.get("custom"), dict):
        d["custom"] = {k: v for k, v in d["custom"].items() if k not in lead_hide}
    if con_hide and isinstance(d.get("contacts"), list):
        d["contacts"] = [{**c, "custom": {k: v for k, v in (c.get("custom") or {}).items() if k not in con_hide}} if isinstance(c, dict) else c for c in d["contacts"]]
    return d


def protect_fields(user, new, old):
    """Keep the stored value of every field this user may not edit (or see)."""
    rules = field_rules()
    r = rank(user)
    lead_lock = {k for k, (_, e) in rules["lead"].items() if r < e}
    con_lock = {k for k, (_, e) in rules["contact"].items() if r < e}
    if not lead_lock and not con_lock:
        return new
    old = old or {}
    d = dict(new)
    if lead_lock:
        cust = dict(d.get("custom") or {})
        oc = old.get("custom") or {}
        for k in lead_lock:
            if k in oc:
                cust[k] = oc[k]
            else:
                cust.pop(k, None)
        d["custom"] = cust
    if con_lock and isinstance(d.get("contacts"), list):
        olds = old.get("contacts") or []
        def match(c):
            for o in olds:
                if isinstance(o, dict) and ((c.get("email") and o.get("email") == c.get("email")) or (c.get("phone") and o.get("phone") == c.get("phone")) or (c.get("name") and o.get("name") == c.get("name"))):
                    return o
            return {}
        fixed = []
        for c in d["contacts"]:
            if not isinstance(c, dict):
                fixed.append(c); continue
            oc = (match(c).get("custom") or {})
            cust = dict(c.get("custom") or {})
            for k in con_lock:
                if k in oc:
                    cust[k] = oc[k]
                else:
                    cust.pop(k, None)
            fixed.append({**c, "custom": cust})
        d["contacts"] = fixed
    return d


def visible(user, collection):
    qs = Record.objects.filter(collection=collection)
    if collection == "leads":
        return qs.filter(lead_scope(user))
    if collection in ("tasks", "activities"):
        if user.is_admin_role:
            return qs
        return qs.filter(lead_id__in=visible_lead_ids(user))
    if collection == "views" and not user.is_admin_role:
        # private Lead Groups are only visible to the person who made them (and admins)
        hidden = qs.filter(data__visibility="private").exclude(created_by=user).values_list("id", flat=True)
        return qs.exclude(id__in=list(hidden))
    return qs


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
        if existing and existing.created_by_id not in (None, user.id) and (existing.data or {}).get("visibility") == "private" and not user.is_admin_role:
            return False, "That Lead Group is private."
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
