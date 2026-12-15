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
from .models import Item, PurchaseRecord, Supplier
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
def import_workbook(path):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out = {"items": 0, "suppliers": 0, "purchases": 0, "sheets": []}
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
                if code is not None and sup is not None and price is not None and date is not None:
                    kind, cols = "purchases", {"code": code, "sup": sup, "price": price, "date": date, "name": name,
                                               "qty": _find(h, "وزن/عدد", "وزنعدد"), "unit": _find(h, "واحد"),
                                               "freight": _find(h, "کرایههرواحد")}
                elif code is not None and name is not None:
                    kind, cols = "items", {"code": code, "name": name, "unit": _find(h, "واحد"), "owner": _find(h, "مسئولپیگیری")}
                elif sup is not None:
                    kind, cols = "suppliers", {"sup": sup, "group": _find(h, "گروهکالایی"), "phone": _find(h, "موبایل", "تلفن")}
                if kind:
                    header = h
                    out["sheets"].append(f"{ws.title}: {dict(items='کالا', suppliers='تأمین‌کننده', purchases='سابقه‌ی خرید')[kind]}")
                continue
            cell = lambda k: (row[cols[k]] if cols.get(k) is not None and cols[k] < len(row) else None)  # noqa: E731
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
    return out
