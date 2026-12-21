import json
from pathlib import Path

from django.db import migrations


def forward(apps, schema_editor):
    from purchasing.qc import KEYWORDS  # plain data
    QcGroup = apps.get_model("purchasing", "QcGroup")
    data = Path(__file__).resolve().parent.parent / "data" / "qc_groups.json"
    for g in json.loads(data.read_text(encoding="utf-8")):
        QcGroup.objects.get_or_create(title=g["title"], defaults={"key": g["key"], "main": g["main"], "kind": g["kind"], "pre_checks": g["pre"],
                                                                  "post_tests": g["post"], "keywords": KEYWORDS.get(g["title"], [])})


class Migration(migrations.Migration):
    dependencies = [("purchasing", "0005_qc_groups")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
