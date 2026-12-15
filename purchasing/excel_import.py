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
from .models import BomLine, Item, ItemPlan, PurchaseRecord, Supplier, Target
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
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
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
    return out


MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
