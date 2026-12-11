from django.db import migrations
from django.db.models import Count


def backfill(apps, schema_editor):
    Candidate = apps.get_model("voting", "Candidate")
    for c in Candidate.objects.annotate(n=Count("votes")):
        if c.vote_count != c.n:
            Candidate.objects.filter(pk=c.pk).update(vote_count=c.n)


class Migration(migrations.Migration):
    dependencies = [("voting", "0002_candidate_vote_count")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
