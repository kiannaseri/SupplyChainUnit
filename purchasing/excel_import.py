"""Reads the company's Excel files without a fixed layout: each sheet's header row is found by its column titles.

- Items: a sheet with «کد کالا» and «نام کالا» / «شرح کالا» (+ «واحد», + «مسئول پیگیری» matched to a buyer by surname).
- Suppliers: a sheet with «نام تأمین‌کننده» (+ «گروه کالایی», «موبایل» / «تلفن»).
- Purchase history: a sheet with «تاریخ», «کد کالا», «نام تامین کننده» and «قیمت واحد» («مشخصات خرید»).
Bank accounts, national ids and addresses are never read."""
import re
from decimal import Decimal, InvalidOperation

import openpyxl
from django.db import transaction

from . import jdate
from .models import BomLine, Item, ItemPlan, PurchaseRecord, Sample, Supplier, Target, TestProfile
from .services import buyers


def norm(s):
    s = str(s or "").replace("ي", "ی").replace("ك", "ک").replace("أ", "ا").replace("ئ", "ی")
    return re.sub(r"[\s‌‏‎()]+", "", s)


def _find(header, *keys, exclude=()):
    keys, exclude = [norm(k) for k in keys], [norm(x) for x in exclude]
    for i, h in enumerate(header):
        if any(k in h for k in keys) and not any(x in h for x in exclude):
            return i
    return None


def _num(v):
    try:
        n = Decimal(jdate.latin(v))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _date(v):
    if hasattr(v, "year"):
        import jdatetime
        d = v.date() if hasattr(v, "date") else v
        return d if d.year > 1900 else jdatetime.date(d.year, d.month, d.day).togregorian()
    try:
        return jdate.parse(str(v).split()[0])
    except (ValueError, IndexError):
        return None


@transaction.atomic
def import_workbook(path, months=None):
    """months: how many months the inventory sheet's consumption covers (for the monthly average)."""
    import jdatetime
    from .testing import set_kinds
    first = openpyxl.load_workbook(path, read_only=True)
    names = set(first.sheetnames)
    first.close()  # Windows: an open handle stops the temp file from being deleted
    if len(names & set(TestProfile.objects.values_list("key", flat=True))) >= 3:
        return import_sample_archive(path)
    if {"لیست کالاها", "آزمون و کنترل کیفیت"} <= names:
        from .qc import import_grouping
        g = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            return {"qc": import_grouping(g)}
        finally:
            g.close()
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        out = {"items": 0, "suppliers": 0, "purchases": 0, "bom": 0, "targets": 0, "stock": 0, "sheets": []}
        jy, jm = jdatetime.date.today().year, jdatetime.date.today().month
        months = months or max(1, jm - 1)
        acc = {}
        people = {norm(u.last_name or u.username): u for u in buyers()}
        for ws in wb.worksheets:
            rows = ws.iter_rows(values_only=True)
            header, kind, cols = None, None, {}
            for n, row in enumerate(rows):
                if header is None:
                    if n > 15:
                        break
                    h = [norm(c) for c in row]
                    code, name = _find(h, "کدکالا"), _find(h, "نامکالا", "شرحکالا")
                    sup = _find(h, "نامتامینکننده", "نامتأمینکننده")
                    price, date = _find(h, "قیمتواحد"), _find(h, "تاریخ", exclude=("فاکتور",))
                    prod, coef = _find(h, "کدمحصول"), _find(h, "ضریبمصرف", exclude=("جایگزین",))
                    tcols = [(i, k) for i, x in enumerate(h) for k, mn in enumerate(MONTHS, 1) if x.startswith(norm("تارگت تولید")) and x.endswith(norm(mn))]
                    rest = _find(h, "مانده")
                    if prod is not None and code is not None and coef is not None:
                        kind, cols = "bom", {"prod": prod, "code": code, "coef": coef, "pname": _find(h, "ناممحصول"),
                                             "name": _find(h, "شرحکالا"), "unit": _find(h, "واحدکالا"), "punit": _find(h, "واحدسنجشمحصول")}
                    elif code is not None and tcols:
                        kind, cols = "targets", {"code": code, "name": name, "months": tcols}
                    elif code is not None and rest is not None:
                        kind, cols = "stock", {"code": code, "name": name, "unit": _find(h, "واحدسنجش"), "rest": rest,
                                               "use": [x for x in (_find(h, "مصرف", exclude=("برگشت",)), _find(h, "صادرهبهتولید"), _find(h, "تحویلفروش")) if x is not None]}
                    elif code is not None and sup is not None and price is not None and date is not None:
                        kind, cols = "purchases", {"code": code, "sup": sup, "price": price, "date": date, "name": name,
                                                   "qty": _find(h, "وزن/عدد", "وزنعدد"), "unit": _find(h, "واحد"),
                                                   "freight": _find(h, "کرایههرواحد")}
                    elif code is not None and name is not None:
                        kind, cols = "items", {"code": code, "name": name, "unit": _find(h, "واحد"), "owner": _find(h, "مسئولپیگیری")}
                    elif sup is not None:
                        kind, cols = "suppliers", {"sup": sup, "group": _find(h, "گروهکالایی"), "phone": _find(h, "موبایل", "تلفن")}
                    if kind:
                        header = h
                        out["sheets"].append(f"{ws.title}: {dict(items='کالا', suppliers='تأمین‌کننده', purchases='سابقه‌ی خرید', bom='فرمول ساخت (BOM)', targets='تارگت تولید', stock='موجودی و مصرف')[kind]}")
                    continue
                cell = lambda k: (row[cols[k]] if cols.get(k) is not None and cols[k] < len(row) else None)  # noqa: E731
                if kind in ("bom", "targets", "stock"):
                    code = jdate.latin(cell("code")).split(".")[0]
                    if not code.isdigit():
                        continue
                    if kind == "bom":
                        pcode = jdate.latin(cell("prod")).split(".")[0]
                        f = _num(cell("coef"))
                        if not pcode.isdigit() or f is None or f <= 0:
                            continue
                        prod = Item.objects.get_or_create(code=pcode, defaults={"name": str(cell("pname") or pcode).strip()[:200], "unit": str(cell("punit") or "")[:30]})[0]
                        comp = Item.objects.get_or_create(code=code, defaults={"name": str(cell("name") or code).strip()[:200], "unit": str(cell("unit") or "")[:30]})[0]
                        BomLine.objects.update_or_create(product=prod, component=comp, defaults={"qty_per_unit": f.quantize(Decimal("0.000001"))})
                        out["bom"] += 1
                    elif kind == "targets":
                        item = Item.objects.get_or_create(code=code, defaults={"name": str(cell("name") or code).strip()[:200]})[0]
                        for ci, mon in cols["months"]:
                            q = _num(row[ci]) if ci < len(row) else None
                            if q and q > 0:
                                Target.objects.update_or_create(item=item, year=jy, month=mon, defaults={"quantity": q.quantize(Decimal("0.001"))})
                                out["targets"] += 1
                    else:
                        a = acc.setdefault(ws.title, {}).setdefault(code, {"stock": Decimal(0), "use": Decimal(0), "name": str(cell("name") or code).strip()[:200], "unit": str(cell("unit") or "")[:30]})
                        a["stock"] += _num(cell("rest")) or 0
                        a["use"] += sum((_num(row[i]) or 0) for i in cols["use"] if i < len(row))
                    continue
                if kind == "items":
                    code = jdate.latin(cell("code")).split(".")[0]
                    name = str(cell("name") or "").strip()
                    if not code.isdigit() or not name:
                        continue
                    owner = people.get(norm(cell("owner"))) if cols.get("owner") is not None else None
                    it, made = Item.objects.get_or_create(code=code, defaults={"name": name[:200], "unit": str(cell("unit") or "")[:30].strip(),
                                                                               "default_assignee": owner})
                    if not made and owner and not it.default_assignee_id:
                        it.default_assignee = owner
                        it.save(update_fields=["default_assignee"])
                    out["items"] += made
                elif kind == "suppliers":
                    name = re.sub(r"\s+", " ", str(cell("sup") or "")).strip()
                    if len(name) < 2 or name.isdigit():
                        continue
                    _, made = Supplier.objects.get_or_create(name=name[:200], defaults={"group": str(cell("group") or "")[:120].strip(),
                                                                                        "phone": jdate.latin(cell("phone"))[:60]})
                    out["suppliers"] += made
                else:
                    code = jdate.latin(cell("code")).split(".")[0]
                    d, price, sup = _date(cell("date")), _num(cell("price")), str(cell("sup") or "").strip()
                    if not code.isdigit() or d is None or not sup or price is None:
                        continue
                    item = Item.objects.filter(code=code).first() or Item.objects.create(
                        code=code, name=str(cell("name") or code)[:200].strip(), unit=str(cell("unit") or "")[:30].strip())
                    qty, fr = _num(cell("qty")), _num(cell("freight"))
                    if PurchaseRecord.objects.filter(item=item, date=d, supplier_name=sup[:200], unit_price=int(price), source="excel").exists():
                        continue
                    PurchaseRecord.objects.create(item=item, date=d, supplier_name=sup[:200], unit_price=int(price), source="excel",
                                                  quantity=qty.quantize(Decimal("0.001")) if qty is not None and qty < Decimal("1e12") else None,
                                                  freight_per_unit=int(fr) if fr is not None and fr < Decimal("1e14") else None)
                    out["purchases"] += 1
        today = jdatetime.date.today().togregorian()
        best = max(acc.values(), key=len) if acc else {}  # چند برگه‌ی موجودی: بزرگ‌ترین مرجع است
        for code, a in best.items():
            item = Item.objects.get_or_create(code=code, defaults={"name": a["name"], "unit": a["unit"]})[0]
            p = ItemPlan.objects.get_or_create(item=item)[0]
            p.stock, p.stock_date = a["stock"].quantize(Decimal("0.001")), today
            if a["use"] > 0:
                p.avg_monthly_use = (a["use"] / months).quantize(Decimal("0.001"))
                p.max_monthly_use = max(p.max_monthly_use, p.avg_monthly_use)
            p.save()
            out["stock"] += 1
    finally:
        wb.close()
    set_kinds()
    return out


def _clean(v):
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return re.sub(r"(\D)[234]$", r"\1", s).strip()


def _result(v):
    t = norm(v)
    if not t:
        return ""
    if "عدم" in t or t.startswith("رد") or "ردشد" in t or "تاییدنیست" in t:
        return "rejected"
    if "مشروط" in t or "ارفاق" in t:
        return "conditional"
    if "موقت" in t:
        return "temporary"
    return "approved" if ("تایید" in t or "تأیید" in t) else ""


def import_sample_archive(path):
    """«بایگانی نمونه های ارسالی از واحد زنجیره تامین»: one sheet per material group. Each row becomes a sample with
    its test answers, linked to that group's test profile. Running it again skips rows already imported."""
    from django.contrib.auth import get_user_model
    wb = openpyxl.load_workbook(path, data_only=True)
    try:
        return _read_archive(wb)
    finally:
        wb.close()


def _read_archive(wb):
    from django.contrib.auth import get_user_model
    user = get_user_model().objects.filter(is_superuser=True).order_by("id").first()
    out = {"samples": 0, "sheets": []}
    profiles = {p.key: p for p in TestProfile.objects.all()}
    for ws in wb.worksheets:
        prof = profiles.get(ws.title)
        if prof is None:
            continue
        hr = next((r for r in range(1, 8) if any(str(c.value or "").strip().startswith("ردیف") for c in ws[r])), None)
        if not hr or hr < 2:
            continue
        spans = [(m.min_col, m.max_col, _clean(ws.cell(hr - 1, m.min_col).value)) for m in ws.merged_cells.ranges if m.min_row == hr - 1]
        for c in ws[hr - 1]:
            if c.value and not any(a <= c.column <= b for a, b, _ in spans):
                spans.append((c.column, c.column, _clean(c.value)))
        heads = {c.column: _clean(c.value) for c in ws[hr] if c.value}
        sec_of = {}
        for a, b, t in spans:
            for i in range(a, b + 1):
                sec_of[i] = re.sub(r"^\d+\s*-\s*", "", t).strip()
                sec_of[i] = "ارزیابی" if sec_of[i] in ("اندگاری طعم", "ماندگاری طعم") else sec_of[i]
        fields = {(sec["title"], f["name"]) for sec in prof.sections for f in sec["fields"]}
        extra_title = "مشخصات تکمیلی نمونه"
        col = lambda *keys: next((i for i, h in heads.items() if any(norm(h).startswith(norm(k)) for k in keys)), None)  # noqa: E731
        c_date, c_code = col("تاریخ دریافت"), col("کد نمونه")
        c_sup = col("برند/تامین", "برند/ تامین", "اسم نمونه برند")
        c_name = col("اسم دقیق", "اسم و نوع", "اسم نمونه", "اسم", "نام میوه", "نوع ادویه", "مشخصات محموله")
        c_res = col("تایید/عدم", "تایید/ عدم", "نتیجه")
        c_notes = [i for i, h in heads.items() if norm(h).startswith(norm("توضیحات")) and "نتیجه" in sec_of.get(i, "") or h == "Analysis report"]
        n = 0
        for r, row in enumerate(ws.iter_rows(min_row=hr + 1, values_only=True), hr + 1):
            get = lambda i: (row[i - 1] if i and i - 1 < len(row) else None)  # noqa: E731
            name, sup, code = _clean(get(c_name)), _clean(get(c_sup)), _clean(get(c_code))
            if not (name or sup or code):
                continue
            answers = {}
            for i, h in heads.items():
                v = get(i)
                if v in (None, "") or i in (c_date, c_code, c_sup, c_name, c_res) or i in c_notes:
                    continue
                key = (sec_of.get(i, ""), h)
                if key not in fields:
                    key = (extra_title, h) if (extra_title, h) in fields else None
                if key:
                    answers.setdefault(key[0], {})[key[1]] = _clean(v)[:200]
            kind_v = answers.get(extra_title, {}).get("نوع", "")
            title = name or (code if re.search("[آ-ی]", code) else "") or kind_v or prof.title
            code = (code or f"ARC-{ws.title[:12]}-{r}")[:50]
            if Sample.objects.filter(code=code, profile=prof, imported=True).exists():
                continue
            if Sample.objects.filter(code=code).exists():
                code = f"{code}-{ws.title[:8]}-{r}"[:60]
                if Sample.objects.filter(code=code).exists():
                    continue
            supplier = None
            if sup and len(sup) >= 2:
                supplier = Supplier.objects.filter(name=sup[:200]).first() or Supplier.objects.create(name=sup[:200], group=prof.title[:120])
            d = _date(str(get(c_date) or "").replace(".", "/")) if get(c_date) else None
            res = _result(get(c_res))
            note = " — ".join(_clean(get(i)) for i in c_notes if get(i))[:500]
            Sample.objects.create(code=code, received_date=d, supplier=supplier, title=title[:200], category=prof.title[:80],
                                  profile=prof, answers=answers, result=res, result_date=d if res else None, note=note,
                                  imported=True, created_by=user)
            n += 1
        out["samples"] += n
        out["sheets"].append(f"{ws.title}: {n} نمونه")
    return out


MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
