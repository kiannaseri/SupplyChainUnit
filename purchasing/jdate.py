"""Jalali dates and Persian digits."""
import datetime as dt

import jdatetime
from django.utils import timezone

FA = "۰۱۲۳۴۵۶۷۸۹"
AR = "٠١٢٣٤٥٦٧٨٩"


def latin(s) -> str:
    s = "" if s is None else str(s)
    for i in range(10):
        s = s.replace(FA[i], str(i)).replace(AR[i], str(i))
    return s.replace("٬", "").replace(",", "").replace("٫", ".").strip()


def fa(s) -> str:
    s = "" if s is None else str(s)
    for i in range(10):
        s = s.replace(str(i), FA[i])
    return s


def parse(s):
    """'1405/09/24' (or 1405-9-24, Persian digits) -> datetime.date; ValueError with a Persian message otherwise."""
    t = latin(s).replace("-", "/").replace(".", "/")
    parts = t.split("/")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError("تاریخ را به شکل ۱۴۰۵/۰۹/۲۴ وارد کنید.")
    y, m, d = (int(p) for p in parts)
    if y < 100:
        y += 1400
    try:
        return jdatetime.date(y, m, d).togregorian()
    except ValueError:
        raise ValueError("این تاریخ وجود ندارد.")


def fmt(d) -> str:
    if not d:
        return ""
    if isinstance(d, dt.datetime):
        d = timezone.localtime(d).date() if timezone.is_aware(d) else d.date()
    return jdatetime.date.fromgregorian(date=d).strftime("%Y/%m/%d")


def fmt_dt(v) -> str:
    if not v:
        return ""
    v = timezone.localtime(v)
    return f"{fmt(v.date())} {v:%H:%M}"


def today() -> dt.date:
    return timezone.localdate()


def today_str() -> str:
    return fmt(today())
