"""Per-lead activity summary, stored on the lead's row (Record.meta).

The Leads screen shows and filters on last call, last email sent and last email open. These used to be
worked out in the browser from every activity, which meant downloading the whole timeline of every lead.
Now the server keeps them on each lead and the page gets them with the leads.

The rules match what the page did before:
  call  = latest "at" of a call
  email = latest "at" of an email whose outcome doesn't start with "received"
  open  = latest "openedAt" of an email
  n     = number of timeline entries

refresh() runs whenever an activity is saved or deleted (see signals.py). When a summary changes, the
lead's updated_at moves too, so open pages pick it up on their next sync.
"""
import re

from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone

RECEIVED = re.compile(r"^received", re.I)
EMPTY = {"call": 0, "email": 0, "open": 0, "n": 0}


def _num(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def compute(Record, lead_ids=None):
    """{lead rid: summary} for the given leads (all leads when lead_ids is None)."""
    qs = Record.objects.filter(collection="activities").exclude(lead_id="")
    if lead_ids is not None:
        qs = qs.filter(lead_id__in=list(lead_ids))
    rows = qs.annotate(
        _type=KeyTextTransform("type", "data"), _at=KeyTextTransform("at", "data"),
        _outcome=KeyTextTransform("outcome", "data"), _open=KeyTextTransform("openedAt", "data"),
    ).values_list("lead_id", "_type", "_at", "_outcome", "_open")
    out = {}
    for lid, typ, at, outcome, opened in rows.iterator(chunk_size=5000):
        s = out.get(lid)
        if s is None:
            s = out[lid] = dict(EMPTY)
        s["n"] += 1
        if typ == "call":
            s["call"] = max(s["call"], _num(at))
        elif typ == "email":
            if not RECEIVED.match(outcome or ""):
                s["email"] = max(s["email"], _num(at))
            s["open"] = max(s["open"], _num(opened))
    return out


def save(Record, sums, lead_ids):
    """Write the summaries of these leads; only rows that changed are touched."""
    now = timezone.now()
    for rec in Record.objects.filter(collection="leads", rid__in=list(lead_ids)).only("id", "rid", "meta"):
        new = sums.get(rec.rid, EMPTY)
        if (rec.meta or {}) != new:
            Record.objects.filter(pk=rec.pk).update(meta=new, updated_at=now)


def refresh(lead_ids):
    from .models import Record

    ids = {i for i in lead_ids if i}
    if ids:
        save(Record, compute(Record, ids), ids)


def rebuild_all(Record):
    """Every lead's summary, from scratch (the migration and the rebuild command use this)."""
    sums = compute(Record)
    now = timezone.now()
    n = 0
    for rec in Record.objects.filter(collection="leads").only("id", "rid", "meta").iterator(chunk_size=2000):
        new = sums.get(rec.rid, EMPTY)
        if (rec.meta or {}) != new:
            Record.objects.filter(pk=rec.pk).update(meta=new, updated_at=now)
            n += 1
    return n
