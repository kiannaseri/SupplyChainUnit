from django import template

from .. import jdate

register = template.Library()


@register.filter
def fa(v):
    return jdate.fa(v)


@register.filter
def jd(v):
    return jdate.fa(jdate.fmt(v))


@register.filter
def jdt(v):
    return jdate.fa(jdate.fmt_dt(v))


@register.filter
def money(v):
    if v in (None, ""):
        return "—"
    return jdate.fa(f"{int(v):,}".replace(",", "٬"))


@register.filter
def qty(v):
    if v in (None, ""):
        return "—"
    s = format(v.normalize(), "f") if hasattr(v, "normalize") else str(v)
    whole, _, frac = s.partition(".")
    return jdate.fa(f"{int(whole):,}".replace(",", "٬") + (f"٫{frac}" if frac else ""))


@register.filter
def split_pairs(v):
    return [tuple(p.split(":", 1)) for p in v.split(",")]


@register.filter
def pct(v):
    return "—" if v is None else jdate.fa(v) + "٪"


@register.filter
def get_item(d, k):
    return d.get(k) if hasattr(d, "get") else None
