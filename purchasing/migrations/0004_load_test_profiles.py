import json
from pathlib import Path

from django.db import migrations


def forward(apps, schema_editor):
    from purchasing.testing import kind_for  # pure function, no model access
    TestProfile = apps.get_model("purchasing", "TestProfile")
    Item = apps.get_model("purchasing", "Item")
    data = Path(__file__).resolve().parent.parent / "data" / "test_profiles.json"
    for p in json.loads(data.read_text(encoding="utf-8")):
        TestProfile.objects.get_or_create(key=p["key"], defaults={"title": p["title"], "kind": p["kind"], "keywords": p["keywords"],
                                                                  "sections": p["sections"], "source": p.get("source", "")})
    for it in Item.objects.filter(kind=""):
        k = kind_for(it.code, it.name)
        if k:
            Item.objects.filter(pk=it.pk).update(kind=str(k))


class Migration(migrations.Migration):
    dependencies = [("purchasing", "0003_test_profiles_photos")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
