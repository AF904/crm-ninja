"""Keep each lead's activity summary (core/summary.py) up to date.

Every way an activity is written (the page, email logging and open tracking, phone calls, the calendar, AI calls,
admin restores) goes through Record.save() or a delete, so these hooks see them all. Bulk writes
(bulk_create / bulk_update / queryset.update) skip the hooks: code that bulk-writes activities must call
summary.refresh() itself, or run `manage.py rebuild_lead_summaries`.
"""
import random
from datetime import timedelta

from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone

from . import fieldscan, summary
from .models import Gone, Record


@receiver(pre_save, sender=Record)
def _remember_old_lead(sender, instance, **kw):
    # an activity moved to another lead (merging duplicates) changes both leads' summaries
    if instance.collection == "activities" and instance.pk:
        instance._old_lead_id = Record.objects.filter(pk=instance.pk).values_list("lead_id", flat=True).first()


@receiver(post_save, sender=Record)
def _saved(sender, instance, created, **kw):
    if instance.collection == "activities":
        summary.refresh({instance.lead_id, getattr(instance, "_old_lead_id", None)})
    elif instance.collection == "leads":
        # new keys join the field list the server filters on (core/fieldscan.py)
        fieldscan.note([instance.data])
        if created:
            # a lead made after its timeline entries (imports) gets its summary right away
            summary.refresh({instance.rid})


@receiver(post_delete, sender=Record)
def _deleted(sender, instance, **kw):
    # pages that already have this record drop it on their next sync (views.collection, "gone")
    Gone.objects.create(collection=instance.collection, rid=instance.rid)
    if random.random() < 0.01:  # now and then forget old ones: a page away longer than this reloads in full
        Gone.objects.filter(at__lt=timezone.now() - timedelta(days=30)).delete()
    if instance.collection == "activities":
        summary.refresh({instance.lead_id})
