"""Incoming quality control by item group («گروه بندی کالا برای آزمون»).

Each QC group has «بررسی‌های قبل از خرید» (checked on the sample, status تأیید شد / ناقص / نامربوط) and
«آزمون‌های کنترل کیفیت بعد از خرید» (run in the lab when the load arrives: result, unit, limit, قبول / مردود / مشروط).
Items get their group from the workbook's item list (by name) or, failing that, from their sub-group or name.
"""
import json
import re
from pathlib import Path

from django.db import transaction

from .models import Item, QcGroup, QcProduct

DATA = Path(__file__).with_name("data") / "qc_groups.json"
PRE_STATUS = [("ok", "تأیید شد"), ("partial", "ناقص"), ("na", "نامربوط")]
POST_STATUS = [("pass", "قبول"), ("fail", "مردود"), ("conditional", "مشروط")]

# زیرگروه‌های فهرست کالاها -> گروه کنترل کیفیت (فهرست گروه‌ها)
SUBGROUP = {
    "ادویه و چاشنی": "ادویه و چاشنی", "ادویه و پودرهای آماده": "ادویه و چاشنی",
    "افزودنی، اسانس و طعم‌دهنده": "افزودنی و اسانس و طعم‌دهنده",
    "حبوبات و غلات": "حبوبات و غلات", "حبوبات سرت‌شده": "حبوبات و غلات",
    "زعفران": "زعفران", "زعفران آماده": "زعفران",
    "قهوه، کاکائو و مواد میکس": "قهوه، کاکائو و مواد میکس", "میکس‌های هالیدی، کافی‌میکس، دسر و شکر": "قهوه، کاکائو و مواد میکس",
    "چای خام (فله)": "چای خام (فله)", "چای آماده": "چای خام (فله)",
    "گیاهان و دمنوش": "گیاهان و دمنوش", "گیاهان و دمنوش (سورت‌شده/آماده)": "گیاهان و دمنوش", "ساشه دمنوش": "گیاهان و دمنوش",
    "سلفون باندرول": "سلفون (رولی، ترس، شرینک، پاکتی)", "سلفون ترس": "سلفون (رولی، ترس، شرینک، پاکتی)",
    "سلفون رولی": "سلفون (رولی، ترس، شرینک، پاکتی)", "سلفون سایر": "سلفون (رولی، ترس، شرینک، پاکتی)",
    "سلفون شرینک": "سلفون (رولی، ترس، شرینک، پاکتی)", "سلفون متالایز": "سلفون (رولی، ترس، شرینک، پاکتی)",
    "سلفون پاکتی": "سلفون (رولی، ترس، شرینک، پاکتی)", "سلفون پوشش تی‌بگ": "سلفون (رولی، ترس، شرینک، پاکتی)",
    "پاکت ساشه": "سلفون (رولی، ترس، شرینک، پاکتی)",
    "کارتن محصول": "کارتن", "کارتن مشترک": "کارتن", "لوازم داخل کارتن (کفی، لایه، منقسم)": "کارتن",
    "جعبه و باکس": "جعبه و باکس", "دایامات (نمایشگر)": "جعبه و باکس",
    "قوطی زعفران و مشترک": "قوطی و درب", "قوطی و درب فلزی": "قوطی و درب", "قوطی و درب پت": "قوطی و درب",
    "لیبل": "لیبل", "برچسب": "لیبل", "اتیکت": "لیبل",
    "کارت زعفران": "کارت و پاکت و استند زعفران", "پاکت زعفران": "کارت و پاکت و استند زعفران", "استند زعفران": "کارت و پاکت و استند زعفران",
    "هولوگرام": "هولوگرام", "پلاستیک و ساک": "پلاستیک و ساک", "چسب": "چسب", "کاغذ پوشش تی‌بگ": "کاغذ پوشش تی‌بگ",
    "نخ، سیم منگنه و فیلتر دستگاه": "نخ، سیم منگنه و فیلتر دستگاه",
}
# برای کالایی که در فهرست نیست: کلمه‌ی اول نام
KEYWORDS = {
    "سلفون (رولی، ترس، شرینک، پاکتی)": ["سلفون", "شرینک", "پاکت ساشه", "فیلم", "متالایز"],
    "کارتن": ["کارتن", "کارتون", "کفی", "منقسم", "لایه کارتن"],
    "جعبه و باکس": ["جعبه", "باکس", "کاور جعبه", "دایامات", "دیسپلی"],
    "قوطی و درب": ["قوطی", "درب", "در قوطی", "شیشه", "بطری"],
    "لیبل": ["لیبل", "برچسب", "اتیکت"],
    "کارت و پاکت و استند زعفران": ["کارت زعفران", "پاکت زعفران", "استند زعفران"],
    "هولوگرام": ["هولوگرام"],
    "پلاستیک و ساک": ["ساک", "نایلون", "کیسه", "پلاستیک"],
    "چسب": ["چسب"],
    "کاغذ پوشش تی‌بگ": ["کاغذ پوشش", "کاغذ تی بگ", "پوشش تی بگ"],
    "نخ، سیم منگنه و فیلتر دستگاه": ["نخ", "سیم منگنه", "فیلتر", "منگنه"],
    "زعفران": ["زعفران", "سرگل", "نگین", "پوشال"],
    "چای خام (فله)": ["چای"],
    "قهوه، کاکائو و مواد میکس": ["قهوه", "کاکائو", "کافی میکس", "کریمر", "فومر", "هات چاکلت", "شکلات", "کاپوچینو", "میکس"],
    "افزودنی و اسانس و طعم‌دهنده": ["اسانس", "طعم دهنده", "آنتی اکسیدان", "اسید سیتریک", "رنگ خوراکی"],
    "حبوبات و غلات": ["لوبیا", "عدس", "نخود", "لپه", "ماش", "برنج", "جو ", "گندم", "ذرت", "سویا"],
    "ادویه و چاشنی": ["ادویه", "پودر", "فلفل", "زردچوبه", "زیره", "دارچین", "زنجبیل", "هل", "میخک", "سماق", "نمک", "سیر", "گلپر"],
    "گیاهان و دمنوش": ["دمنوش", "گل", "آویشن", "بابونه", "نعنا", "بهارنارنج", "به لیمو", "سنبل", "اسطوخودوس", "چای ترش", "گیاه"],
}


def norm(s):
    s = str(s or "").replace("ي", "ی").replace("ك", "ک").replace("ۀ", "ه").replace("ـ", "").replace("\u200c", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def key(s):
    return re.sub(r"[\s()\-_/.،,*]+", "", norm(s)).replace("ئ", "ی").replace("أ", "ا").replace("آ", "ا")


def load_groups(overwrite=False):
    n = 0
    for g in json.loads(DATA.read_text(encoding="utf-8")):
        obj = QcGroup.objects.filter(title=g["title"]).first() or QcGroup.objects.filter(key=g["key"]).first()
        if obj and not overwrite:
            continue
        obj = obj or QcGroup(key=g["key"])
        obj.title, obj.main, obj.kind, obj.pre_checks, obj.post_tests = g["title"], g["main"], g["kind"], g["pre"], g["post"]
        obj.keywords = KEYWORDS.get(g["title"], [])
        obj.save()
        n += 1
    return n


def guess(item):
    """(group, reason) for an item: its saved group, then its sub-group, then words in its name."""
    if item is None:
        return None, ""
    if item.qc_group_id and item.qc_group.active:
        return item.qc_group, "گروه همین کالا"
    groups = {g.title: g for g in QcGroup.objects.filter(active=True)}
    if item.group_sub and SUBGROUP.get(item.group_sub) in groups:
        return groups[SUBGROUP[item.group_sub]], "زیرگروه کالا"
    name = " " + norm(item.name) + " "
    best = None
    for g in groups.values():
        for w in g.keywords or []:
            w = norm(w)
            if w and (" " + w) in name:
                pos = name.index(" " + w)  # a word near the start of the name says more ("جعبه دمنوش" is a box)
                if best is None or pos < best[0] or (pos == best[0] and len(w) > best[1]):
                    best = (pos, len(w), g)
    return (best[2], "از روی نام کالا") if best else (None, "")


def as_json():
    return {g.key: {"title": g.title, "main": g.main, "pre": g.pre_checks, "post": g.post_tests} for g in QcGroup.objects.filter(active=True)}


_NUM = re.compile(r"[-+]?\d+(?:[.,/٫]\d+)?")


def _num(s):
    s = str(s or "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789."))
    m = _NUM.search(s)
    return float(m.group().replace(",", ".").replace("/", ".")) if m else None


def evaluate(value, limit):
    """'pass' / 'fail' when the limit reads as a bound (حداکثر ۱۲، ≤12، حداقل ۳۰، 10-12), else ''."""
    v = _num(value)
    lim = str(limit or "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٫", "0123456789."))
    if v is None or not lim.strip():
        return ""
    rng = re.match(r"^\s*([-+]?\d+(?:\.\d+)?)\s*(?:-|تا|–)\s*([-+]?\d+(?:\.\d+)?)\s*$", lim)
    if rng:
        a, b = sorted((float(rng.group(1)), float(rng.group(2))))
        return "pass" if a <= v <= b else "fail"
    n = _num(lim)
    if n is None:
        return ""
    if re.search(r"حداکثر|کمتر|max|≤|<=|<|زیر", lim, re.I):
        return "pass" if v <= n else "fail"
    if re.search(r"حداقل|بیشتر|min|≥|>=|>|بالای", lim, re.I):
        return "pass" if v >= n else "fail"
    return ""


def read_post(group, data):
    out = {}
    for i, t in enumerate(group.post_tests if group else []):
        row = {k: (data.get(f"q{k[0]}_{i}") or "").strip()[:200] for k in ("value", "limit", "status", "note")}
        if row["status"] not in ("", "pass", "fail", "conditional"):
            row["status"] = ""
        if not row["status"]:
            row["status"] = evaluate(row["value"], row["limit"])
        if any(row.values()):
            row["unit"] = t.get("unit", "")
            out[t["title"]] = row
    return out


def read_pre(group, data):
    out = {}
    for i, c in enumerate(group.pre_checks if group else []):
        st, note = data.get(f"p_s_{i}") or "", (data.get(f"p_n_{i}") or "").strip()[:200]
        if st in dict(PRE_STATUS) or note:
            out[c["title"]] = {"status": st if st in dict(PRE_STATUS) else "", "note": note}
    return out


def last_limits(item, group, exclude=None):
    """Limits used last time for this item (else this group), so the lab doesn't retype them."""
    from .models import Inbound
    for qs in (Inbound.objects.filter(item=item), Inbound.objects.filter(qc_group=group)):
        for inb in qs.exclude(pk=exclude).exclude(qc_results={}).order_by("-id")[:5]:
            lim = {k: v.get("limit") for k, v in inb.qc_results.items() if v.get("limit")}
            if lim:
                return lim
    return {}


def summary(qs=None):
    """Like the workbook's «خلاصه دفتر»: loads per group, pass / fail / conditional, rejection %."""
    from django.db.models import Count, Q

    from .models import Inbound
    qs = qs if qs is not None else Inbound.objects.all()
    rows = (qs.exclude(qc_group=None).values("qc_group__title")
            .annotate(n=Count("id"), ok=Count("id", filter=Q(lab_result="pass")), fail=Count("id", filter=Q(lab_result="fail")),
                      cond=Count("id", filter=Q(lab_result="conditional"))).order_by("qc_group__key"))
    out = [dict(r, title=r["qc_group__title"], pct=round(100 * r["fail"] / r["n"], 1) if r["n"] else 0) for r in rows]
    tot = {k: sum(r[k] for r in out) for k in ("n", "ok", "fail", "cond")}
    tot["pct"] = round(100 * tot["fail"] / tot["n"], 1) if tot["n"] else 0
    return out, tot


@transaction.atomic
def import_grouping(wb):
    """The grouping workbook: refresh the groups from «آزمون و کنترل کیفیت» and give each listed item its group."""
    clean = lambda s: re.sub(r"\s+", " ", str(s or "")).strip()  # noqa: E731
    load_groups()
    groups = {g.title: g for g in QcGroup.objects.all()}
    fresh = {}
    for r in wb["آزمون و کنترل کیفیت"].iter_rows(min_row=2, values_only=True):
        if not r or not r[1]:
            continue
        g = fresh.setdefault(clean(r[1]), {"main": clean(r[2]), "pre": [], "post": []})
        row = {"title": clean(r[5]), "desc": clean(r[6]), "type": clean(r[4])}
        (g["pre"] if clean(r[3]).startswith("قبل") else g["post"]).append(row)
    out = {"groups": 0, "items": 0, "not_found": []}
    for title, g in fresh.items():
        obj = groups.get(title) or QcGroup(key=f"qc-{QcGroup.objects.count() + 1:02d}", title=title, keywords=KEYWORDS.get(title, []))
        units = {t["title"]: t.get("unit", "") for t in (obj.post_tests or [])}
        for t in g["post"]:
            t["unit"] = units.get(t["title"], "")
        obj.main, obj.pre_checks, obj.post_tests = g["main"], g["pre"], g["post"]
        obj.kind = "raw" if g["main"].startswith("مواد اولیه") else "packaging"
        obj.save()
        groups[title] = obj
        out["groups"] += 1
    by_name = {}
    for it in Item.objects.only("id", "name"):
        by_name.setdefault(key(it.name), []).append(it.id)
    out["products"] = 0
    seen = set()
    for r in wb["لیست کالاها"].iter_rows(min_row=2, values_only=True):
        if not r or not r[1]:
            continue
        name, main, sub = clean(r[1])[:200], clean(r[2])[:80], clean(r[3])[:120]
        family, code = clean(r[4] if len(r) > 4 else "")[:120], clean(r[5] if len(r) > 5 else "")[:10]
        if key(name) in seen:
            continue
        seen.add(key(name))
        g = groups.get(SUBGROUP.get(sub, ""))
        ids = by_name.get(key(name))
        QcProduct.objects.update_or_create(name=name, defaults={"main": main, "sub": sub, "family": family, "group_code": code,
                                                                "qc_group": g, "item_id": ids[0] if ids else None})
        out["products"] += 1
        if not ids:
            out["not_found"].append(name)
            continue
        Item.objects.filter(id__in=ids).update(group_code=code, group_main=main, group_sub=sub, qc_group=g)
        out["items"] += len(ids)
    return out


def catalog():
    """For the samples page's cascading lists: main group -> sub-group -> product."""
    prods = list(QcProduct.objects.select_related("qc_group", "item").order_by("group_code", "name"))
    mains, subs = [], {}
    for p in prods:
        if p.main not in subs:
            mains.append(p.main)
            subs[p.main] = []
        if p.sub not in subs[p.main]:
            subs[p.main].append(p.sub)
    return {"mains": mains, "subs": subs,
            "products": [{"id": p.id, "name": p.name, "main": p.main, "sub": p.sub, "family": p.family, "code": p.group_code,
                          "qc": p.qc_group.key if p.qc_group else "", "qc_title": p.qc_group.title if p.qc_group else "",
                          "item": p.item.code if p.item else ""} for p in prods]}


def groups_summary():
    """«خلاصه گروه‌ها»: code, main group, sub-group, number of products, QC group and its test counts."""
    from django.db.models import Count
    rows = (QcProduct.objects.values("group_code", "main", "sub", "qc_group__title", "qc_group__key")
            .annotate(n=Count("id"), linked=Count("item")).order_by("group_code"))
    g = {x.key: x for x in QcGroup.objects.all()}
    out = []
    for r in rows:
        grp = g.get(r["qc_group__key"])
        out.append({"code": r["group_code"], "main": r["main"], "sub": r["sub"], "n": r["n"], "linked": r["linked"],
                    "qc": r["qc_group__title"] or "", "pre": len(grp.pre_checks) if grp else 0, "post": len(grp.post_tests) if grp else 0})
    return out
