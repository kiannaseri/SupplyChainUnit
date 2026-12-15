"""Rules of stage 1. Every value comes from a person, so each one is checked and refused with a Persian message."""
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from . import jdate
from .models import Inquiry, Item, Notification, PurchaseRecord, Request, Supplier, display_name

User = get_user_model()
MANAGER, BUYER = "manager", "buyer"


class Invalid(Exception):
    """A user error: message is shown next to the form."""


def is_manager(u):
    return u.is_authenticated and (u.is_superuser or u.groups.filter(name=MANAGER).exists())


def is_buyer(u):
    return u.is_authenticated and u.groups.filter(name=BUYER).exists()


def buyers():
    return User.objects.filter(groups__name=BUYER, is_active=True).order_by("last_name", "username")


def managers():
    return User.objects.filter(groups__name=MANAGER, is_active=True)


def notify(users, text, link=""):
    Notification.objects.bulk_create([Notification(user=u, text=text[:300], link=link) for u in users])


def text(v, n, label=None, required=False):
    s = (v or "").strip()[:n] if isinstance(v, str) else ""
    if required and not s:
        raise Invalid(f"{label} را وارد کنید.")
    return s


def date(v, label):
    if not (v or "").strip():
        raise Invalid(f"{label} را وارد کنید.")
    try:
        return jdate.parse(v)
    except ValueError as e:
        raise Invalid(f"{label}: {e}")


def number(v, label, *, integer=False, lo=None, hi=None, allow_zero=False):
    s = jdate.latin(v)
    if not s:
        raise Invalid(f"{label} را وارد کنید.")
    try:
        n = Decimal(s)
    except InvalidOperation:
        raise Invalid(f"{label} باید عدد باشد.")
    if not n.is_finite() or n < 0 or (n == 0 and not allow_zero) or n > Decimal("1e14"):
        raise Invalid(f"{label} نامعتبر است.")
    if integer:
        if n != n.to_integral_value():
            raise Invalid(f"{label} باید عدد صحیح باشد.")
        n = int(n)
    if (lo is not None and n < lo) or (hi is not None and n > hi):
        raise Invalid(f"{label} باید بین {jdate.fa(lo)} و {jdate.fa(hi)} باشد.")
    return n


# ---------------------------------------------------------------- مرحله ۱ — مدیر: اعلام نیاز
@transaction.atomic
def save_request(user, data, request_obj=None):
    if not is_manager(user):
        raise Invalid("فقط مدیر درخواست ثبت می‌کند.")
    code = text(data.get("code"), 30, "کد کالا", True)
    name = text(data.get("name"), 200, "نام کالا", True)
    unit = text(data.get("unit"), 30, "واحد سنجش", True)
    need = date(data.get("need_date"), "تاریخ اعلام نیاز")
    qty = number(data.get("quantity"), "میزان نیاز").quantize(Decimal("0.001"))
    try:
        assignee = buyers().get(pk=int(data.get("assignee") or 0))
    except (User.DoesNotExist, ValueError):
        raise Invalid("مسئول پیگیری را از فهرست انتخاب کنید.")
    try:
        priority = int(data.get("priority") or 0)
    except ValueError:
        priority = 0
    if priority not in Request.Priority.values:
        raise Invalid("اولویت را انتخاب کنید.")
    item, made = Item.objects.get_or_create(code=jdate.latin(code), defaults={"name": name, "unit": unit})
    if not made and (item.name != name or item.unit != unit):
        item.name, item.unit = name, unit
        item.save(update_fields=["name", "unit"])
    r = request_obj or Request(number=(Request.objects.aggregate(m=Max("number"))["m"] or 0) + 1, created_by=user)
    old_assignee = r.assignee_id if request_obj else None
    if request_obj and not request_obj.is_open and request_obj.status != Request.Status.WAITING:
        raise Invalid("درخواستِ تصمیم‌گرفته یا لغوشده قابل ویرایش نیست.")
    r.item, r.need_date, r.quantity, r.unit, r.assignee, r.priority = item, need, qty, unit, assignee, priority
    r.description = text(data.get("description"), 2000)
    if old_assignee and old_assignee != assignee.id:
        r.status, r.seen_at = Request.Status.NEW, None
    r.save()
    if old_assignee != assignee.id:
        notify([assignee], f"درخواست خرید {r.number} ({r.get_priority_display()}): {item.name} — {jdate.fa(qty.normalize())} {unit}",
               f"/requests/{r.id}/")
    if not item.default_assignee_id:
        item.default_assignee = assignee
        item.save(update_fields=["default_assignee"])
    return r


def cancel_request(user, r):
    if not is_manager(user):
        raise Invalid("فقط مدیر درخواست را لغو می‌کند.")
    if r.status in (Request.Status.APPROVED, Request.Status.CANCELLED):
        raise Invalid("این درخواست قابل لغو نیست.")
    r.status = Request.Status.CANCELLED
    r.save(update_fields=["status"])
    notify([r.assignee], f"درخواست خرید {r.number} ({r.item.name}) لغو شد.", f"/requests/{r.id}/")


def mark_seen(user, r):
    if user.id == r.assignee_id and r.status == Request.Status.NEW:
        r.status, r.seen_at = Request.Status.IN_PROGRESS, timezone.now()
        r.save(update_fields=["status", "seen_at"])


def visible_requests(user):
    qs = Request.objects.select_related("item", "assignee")
    return qs if is_manager(user) else qs.filter(assignee=user)


# ---------------------------------------------------------------- مرحله ۱ — کارشناس: استعلام
def _can_edit_inquiries(user, r):
    if user.id != r.assignee_id and not is_manager(user):
        raise Invalid("این درخواست به شما سپرده نشده است.")
    if not r.is_open:
        raise Invalid("برای این درخواست دیگر استعلام ثبت نمی‌شود (منتظر تأیید یا تصمیم‌گرفته).")


@transaction.atomic
def save_inquiry(user, r, data, inquiry=None):
    _can_edit_inquiries(user, r)
    if inquiry is not None and inquiry.decision:
        raise Invalid("استعلامِ تصمیم‌گرفته قابل ویرایش نیست.")
    q = inquiry or Inquiry(request=r, created_by=user)
    q.inquiry_date = date(data.get("inquiry_date"), "تاریخ استعلام")
    sup = text(data.get("supplier"), 200, "تأمین‌کننده", True)
    q.supplier = Supplier.objects.filter(name=sup).first() or Supplier.objects.create(name=sup)
    q.unit_price = number(data.get("unit_price"), "قیمت واحد", integer=True)
    pt = data.get("payment_type") or ""
    if pt not in Inquiry.Payment.values:
        raise Invalid("شرایط پرداخت را انتخاب کنید (نقد، روزانه یا ماهانه).")
    q.payment_type = pt
    if pt == Inquiry.Payment.DAILY:
        q.payment_period = number(data.get("payment_days"), "تعداد روز", integer=True, lo=1, hi=29)
    elif pt == Inquiry.Payment.MONTHLY:
        q.payment_period = number(data.get("payment_months"), "تعداد ماه", integer=True, lo=1, hi=4)
    else:
        q.payment_period = None
    fr = data.get("has_freight") or ""
    if fr not in ("yes", "no"):
        raise Invalid("مشخص کنید کرایه‌ی ارسال بار دارد یا ندارد.")
    q.has_freight = fr == "yes"
    q.freight_per_kg = number(data.get("freight_per_kg"), "کرایه‌ی تخمینی هر کیلو", integer=True) if q.has_freight else None
    q.delivery_workdays = number(data.get("delivery_workdays"), "زمان تحویل (روز کاری)", integer=True, lo=1, hi=365)
    basis = data.get("delivery_basis") or ""
    if basis not in Inquiry.Basis.values:
        raise Invalid("مشخص کنید زمان تحویل از کِی شمرده می‌شود.")
    q.delivery_basis = basis
    q.description = text(data.get("description"), 2000, "توضیحات کارشناس", True)
    q.save()
    if r.status in (Request.Status.NEW, Request.Status.REJECTED):
        r.status = Request.Status.IN_PROGRESS
        r.save(update_fields=["status"])
    return q


def delete_inquiry(user, q):
    _can_edit_inquiries(user, q.request)
    if q.decision:
        raise Invalid("استعلامِ تصمیم‌گرفته حذف نمی‌شود.")
    q.delete()


def send_for_approval(user, r):
    if user.id != r.assignee_id:
        raise Invalid("فقط مسئول پیگیری درخواست را برای تأیید می‌فرستد.")
    if not r.is_open:
        raise Invalid("این درخواست قبلاً فرستاده شده یا بسته است.")
    if not r.inquiries.filter(decision="").exists():
        raise Invalid("دست‌کم یک استعلام جدید ثبت کنید.")
    r.status, r.sent_at = Request.Status.WAITING, timezone.now()
    r.save(update_fields=["status", "sent_at"])
    notify(managers(), f"{display_name(user)} استعلام‌های درخواست {r.number} ({r.item.name}) را برای تأیید فرستاد.", f"/requests/{r.id}/")


# ---------------------------------------------------------------- مرحله ۱ — مدیر: تأیید / عدم تأیید / موقت
@transaction.atomic
def decide(user, q, data):
    if not is_manager(user):
        raise Invalid("فقط مدیر تصمیم می‌گیرد.")
    r = Request.objects.select_for_update().get(pk=q.request_id)
    if r.status not in (Request.Status.WAITING, Request.Status.TEMPORARY):
        raise Invalid("این درخواست منتظر تأیید نیست.")
    if q.decision in (Inquiry.Decision.APPROVED, Inquiry.Decision.REJECTED):
        raise Invalid("برای این استعلام قبلاً تصمیم گرفته شده است.")
    d = data.get("decision") or ""
    if d not in ("approved", "rejected", "temporary"):
        raise Invalid("تأیید، عدم تأیید یا موقت را انتخاب کنید.")
    q.decision = d
    q.decision_date = date(data.get("decision_date"), "تاریخ تأیید مدیریت")
    q.decision_note = text(data.get("decision_note"), 500)
    if d == "rejected" and not q.decision_note:
        raise Invalid("برای عدم تأیید، دلیل را بنویسید.")
    q.decided_by, q.decided_at = user, timezone.now()
    q.save()
    if d == "approved":
        r.inquiries.exclude(pk=q.pk).filter(decision__in=("", "temporary")).update(
            decision="rejected", decision_note="استعلام دیگری تأیید شد", decided_by=user, decided_at=timezone.now(), decision_date=q.decision_date)
        PurchaseRecord.objects.update_or_create(inquiry=q, defaults={
            "item": r.item, "date": q.decision_date, "supplier_name": q.supplier.name, "unit_price": q.unit_price, "quantity": r.quantity,
            "freight_per_unit": q.freight_per_kg if q.has_freight else None, "payment": q.payment_title, "source": "inquiry"})
        r.status = Request.Status.APPROVED
        r.save(update_fields=["status"])
        from .ops import create_order
        create_order(q)
    elif d == "temporary":
        r.status = Request.Status.TEMPORARY
    elif not r.inquiries.filter(decision__in=("", "temporary")).exists():
        r.status = Request.Status.REJECTED
    r.save(update_fields=["status"])
    word = {"approved": "تأیید شد", "rejected": "تأیید نشد", "temporary": f"موقت تأیید شد تا {jdate.fa(jdate.fmt(q.decision_date))}"}[d]
    notify([r.assignee], f"استعلام {q.supplier.name} برای درخواست {r.number} ({r.item.name}) {word}.", f"/requests/{r.id}/")
    return q


# ---------------------------------------------------------------- سوابق: آخرین خرید و آخرین استعلام
def history(item, exclude_request=None, n=5):
    if item is None:
        return {"purchases": [], "inquiries": []}
    inq = Inquiry.objects.filter(request__item=item).select_related("supplier", "request").order_by("-inquiry_date", "-id")
    if exclude_request:
        inq = inq.exclude(request=exclude_request)
    return {"purchases": list(item.purchases.all()[:n]), "inquiries": list(inq[:n])}


def item_info(code):
    item = Item.objects.filter(code=jdate.latin(code)).select_related("default_assignee").first()
    if not item:
        return None
    h = history(item, n=3)
    p = h["purchases"][0] if h["purchases"] else None
    i = h["inquiries"][0] if h["inquiries"] else None
    return {"code": item.code, "name": item.name, "unit": item.unit, "assignee": item.default_assignee_id,
            "last_purchase": p and {"date": jdate.fmt(p.date), "supplier": p.supplier_name, "unit_price": p.unit_price,
                                    "quantity": str(p.quantity.normalize()) if p.quantity is not None else ""},
            "last_inquiry": i and {"date": jdate.fmt(i.inquiry_date), "supplier": i.supplier.name, "unit_price": i.unit_price,
                                   "payment": i.payment_title}}
