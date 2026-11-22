from django.core.management.base import BaseCommand

from graveguard.models import MemorialRecord


class Command(BaseCommand):
    help = (
        "One-time fix for records that were already marked as paid before automatic "
        "leases existed: mark them as paid through their current lease term."
    )

    def handle(self, *args, **opts):
        updated = skipped = 0
        qs = MemorialRecord.objects.exclude(status="vacant").filter(is_paid=True)
        for r in qs:
            n = r.lease_term_number
            if not n:
                skipped += 1   # no readable death date
                continue
            if (r.paid_through_term or 0) >= n:
                continue
            # .update() changes only this one column
            MemorialRecord.objects.filter(pk=r.pk).update(paid_through_term=n)
            updated += 1
        self.stdout.write(self.style.SUCCESS(
            f"Marked {updated} paid record(s) as paid through their current term. "
            f"Skipped {skipped} (no readable death date)."
        ))