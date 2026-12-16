"""Test profiles: which tests a sample or an incoming load gets.

Profiles come from the sheets of «بایگانی نمونه های ارسالی از واحد زنجیره تامین» (one sheet per material group),
plus a lab profile for bulk raw materials, a packaging (ملزومات) profile and a final-product profile.
The flow: pick the item -> its kind (raw material / packaging / product) -> the profile for that item.
"""
import json
import re
from pathlib import Path

from .models import Item, TestProfile

DATA = Path(__file__).with_name("data") / "test_profiles.json"
PACKAGING_WORDS = ("جعبه", "کارتن", "کارتون", "قوطی", "درب ", "سلفون", "لفاف", "برچسب", "لیبل", "کیسه", "پاکت", "فویل",
                   "نخ تی", "تگ", "ساشه", "شیرینگ", "شرینگ", "کفی", "سینی", "ظرف", "بطری", "شیشه", "در قوطی", "نوار چسب", "استرچ")
FLAVOR_WORDS = ("اسانس", "طعم دهنده", "طعم‌دهنده", "طعمدهنده", "flavor", "flavour", "flv", "aroma")


def load_profiles(overwrite=False):
    """Creates missing profiles from the bundled file. Existing ones (maybe edited by the manager) are kept."""
    n = 0
    for p in json.loads(DATA.read_text(encoding="utf-8")):
        obj = TestProfile.objects.filter(key=p["key"]).first()
        if obj and not overwrite:
            continue
        obj = obj or TestProfile(key=p["key"])
        obj.title, obj.kind, obj.keywords, obj.sections, obj.source = p["title"], p["kind"], p["keywords"], p["sections"], p.get("source", "")
        obj.save()
        n += 1
    return n


def norm(s):
    s = (s or "").lower().replace("ي", "ی").replace("ك", "ک").replace("‌", " ").replace("ـ", "")
    return re.sub(r"\s+", " ", s).strip()


def kind_for(code, name=""):
    """Item kind from the company's coding: 1002/1008/1011 ملزومات, 10xx مواد اولیه, 2xxx-4xxx و 8xxx محصول."""
    code, n = (code or "").strip(), norm(name)
    if code[:4] in ("1002", "1008", "1011") or any(n.startswith(norm(w)) for w in PACKAGING_WORDS):
        return Item.Kind.PACKAGING
    if code[:2] == "10":
        return Item.Kind.RAW
    if code[:1] in ("2", "3", "4", "8"):
        return Item.Kind.PRODUCT
    if code[:1] in ("5", "6", "7", "9"):
        return Item.Kind.OTHER
    return ""


def set_kinds(only_empty=True):
    qs = Item.objects.filter(kind="") if only_empty else Item.objects.all()
    n = 0
    for it in qs.iterator():
        k = kind_for(it.code, it.name)
        if k and k != it.kind:
            Item.objects.filter(pk=it.pk).update(kind=k)
            n += 1
    return n


def _score(p, text):
    best = 0
    for w in p.keywords or []:
        w = norm(w)
        if w and re.search(r"(^|\s)" + re.escape(w), text):
            best = max(best, len(w))
    return best


def guess(item=None, name="", kind=""):
    """Returns (profile, reason). The item's own saved profile wins; then kind; then keywords in the name."""
    if item is not None:
        if item.test_profile_id and item.test_profile.active:
            return item.test_profile, "آزمون‌های همیشگی این کالا"
        name, kind = name or item.name, kind or item.kind or kind_for(item.code, item.name)
    profiles = list(TestProfile.objects.filter(active=True))
    by_key = {p.key: p for p in profiles}
    if kind == Item.Kind.PACKAGING:
        return by_key.get("packaging"), "ملزومات"
    text = norm(name)
    flavor = any(norm(w) in text for w in FLAVOR_WORDS)
    scored = []
    for p in profiles:
        if p.kind != TestProfile.Kind.RAW:
            continue
        sc = _score(p, text)
        if not sc:
            continue
        is_flavor = any(w in p.key.lower() for w in ("flavor", "vanilla", "cardamom", "bergamot", "enhancer", "extracts-"))
        sc += 50 if flavor == is_flavor else 0
        scored.append((sc, p))
    if scored:
        scored.sort(key=lambda x: -x[0])
        return scored[0][1], "بر اساس نام کالا"
    if kind == Item.Kind.PRODUCT:
        return by_key.get("final-product"), "محصول"
    if kind == Item.Kind.RAW:
        return by_key.get("lab-bulk"), "مواد اولیه (آزمون آزمایشگاهی)"
    return None, ""


def grouped():
    """Active profiles grouped for a drop-down: [(kind title, [profiles])]."""
    out = []
    for k, t in TestProfile.Kind.choices:
        ps = [p for p in TestProfile.objects.filter(active=True) if p.kind == k]
        if ps:
            out.append((t, ps))
    return out


def as_json():
    return {p.key: {"id": p.id, "title": p.title, "kind": p.kind, "kind_title": p.get_kind_display(), "sections": p.sections, "source": p.source}
            for p in TestProfile.objects.filter(active=True)}


def read_answers(profile, data):
    """Reads fields named t_<section>_<field> (and s_... for the standard of a measured field)."""
    if profile is None:
        return {}
    out = {}
    for si, sec in enumerate(profile.sections):
        vals = {}
        for fi, f in enumerate(sec.get("fields", [])):
            v = (data.get(f"t_{si}_{fi}") or "").strip()[:200]
            if f.get("measure"):
                std = (data.get(f"s_{si}_{fi}") or "").strip()[:60]
                if v or std:
                    vals[f["name"]] = {"v": v, "std": std}
            elif v:
                vals[f["name"]] = v
        if vals:
            out[sec["title"]] = vals
    return out


def rows(profile, answers):
    """For display: [(section, [(field, value, standard)])] in profile order, then anything not in the profile."""
    answers = answers or {}
    out, seen = [], set()
    for sec in (profile.sections if profile else []):
        got = answers.get(sec["title"], {})
        items = []
        for f in sec.get("fields", []):
            v = got.get(f["name"])
            if v in (None, ""):
                continue
            items.append((f["name"], v.get("v") if isinstance(v, dict) else v, v.get("std", "") if isinstance(v, dict) else ""))
        seen.add(sec["title"])
        if items:
            out.append((sec["title"], items))
    for t, got in answers.items():
        if t not in seen and isinstance(got, dict):
            out.append((t, [(k, v.get("v") if isinstance(v, dict) else v, v.get("std", "") if isinstance(v, dict) else "") for k, v in got.items()]))
    return out


def parse_profile_text(text):
    """Manager's plain-text editor: '## section' lines start a section; each other line is a field.
    'field | واحد' marks a measured field (result + standard); 'field: a / b / c' gives suggestions."""
    sections, cur = [], None
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            cur = {"title": line.lstrip("#").strip()[:120], "fields": []}
            sections.append(cur)
            continue
        if cur is None:
            cur = {"title": "آزمون‌ها", "fields": []}
            sections.append(cur)
        name, sug = line, []
        if ":" in line:
            name, rest = line.split(":", 1)
            sug = [x.strip()[:40] for x in rest.split("/") if x.strip()][:10]
        f = {"name": name.strip()[:120], "suggest": sug}
        if "|" in f["name"]:
            n, unit = f["name"].split("|", 1)
            f.update(name=n.strip(), measure=True, unit=unit.strip()[:20])
        if f["name"]:
            cur["fields"].append(f)
    return [s for s in sections if s["fields"]]


def profile_text(p):
    lines = []
    for s in p.sections:
        lines.append("## " + s["title"])
        for f in s.get("fields", []):
            name = f["name"] + (f" | {f.get('unit') or 'استاندارد'}" if f.get("measure") else "")
            lines.append(name + (": " + " / ".join(f["suggest"]) if f.get("suggest") else ""))
        lines.append("")
    return "\n".join(lines).strip()
