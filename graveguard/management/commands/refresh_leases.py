from django.core.management.base import BaseCommand

from graveguard.models import MemorialRecord  # <-- replace "yourapp" with your app folder name


class Command(BaseCommand):
    help = "Recompute lease_years and next_due_date from death dates (safe to run any time)."

    def handle(self, *args, **opts):
        updated = skipped = 0
        for r in MemorialRecord.objects.exclude(status="vacant"):
            end = r.lease_end_date
            if not end:
                skipped += 1
                continue
            # .update() changes only these two columns: no payments, logs or other fields are touched
            MemorialRecord.objects.filter(pk=r.pk).update(
                lease_years=r._computed_years_left(),
                next_due_date=end,
            )
            updated += 1
        self.stdout.write(self.style.SUCCESS(
            f"Updated {updated}, skipped {skipped} (no readable death date)."
        ))