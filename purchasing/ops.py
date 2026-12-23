"""After the manager approves an inquiry: purchase order follow-up, reminders, samples, inbound control, damage and returns,
outsourcing, MRP, work reports, evaluation and report data. Follows the approved design; stage 2 details may change it."""
import datetime as dt
import math
from collections import defaultdict
from decimal import Decimal

import jdatetime
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Max, Q, Sum
from django.utils import timezone

from . import jdate
from .models import (BomLine, Photo, QcGroup, TestProfile, BuyerRating, Defect, DefectAction, FollowUp, Inbound, Inquiry, Item, ItemPlan, Notification, OutsourceJob,
                     PurchaseOrder, PurchaseRecord, Reminder, Request, Sample, Settings, StockReturn, Supplier, Target, WorkReport,
                     display_name)
from .services import Invalid, buyers, date, is_manager, managers, notify, number, text

User = get_user_model()
D0 = Decimal(0)


def _next(model):
    return (model.objects.aggregate(m=Max("number"))["m"] or 0) + 1


def find_item(code, empty_msg="کد کالا را وارد کنید."):
    """Item by code, with a message that says what is actually wrong."""
    code = jdate.latin(code or "").strip()
    if not code:
        raise Invalid(empty_msg)
    item = Item.objects.filter(code=code).first()
    if item:
        return item
    if not Item.objects.exists():
        raise Invalid("هنوز هیچ کالایی در برنامه نیست. اول با حساب مدیر از «ورود از اکسل» فایل کالاها "
                      "(«هزینه باربری هر کالا») را وارد کنید.")
    raise Invalid(f"کالایی با کد {jdate.fa(code)} در برنامه نیست. کد را بررسی کنید.")


def parse_dt(v, label):
    s = jdate.latin(v or "").replace("T", " ")
    if not s:
        raise Invalid(f"{label} را وارد کنید.")
    day, _, hm = s.partition(" ")
    try:
        d = jdate.parse(day)
        h, m = (int(x) for x in (hm or "09:00").split(":")[:2])
        return timezone.make_aware(dt.datetime(d.year, d.month, d.day, h, m))
    except (ValueError, TypeError):
        raise Invalid(f"{label} نامعتبر است؛ نمونه: ۱۴۰۵/۰۹/۲۵ ۱۰:۰۰")


def opt_date(v, label):
    return date(v, label) if (v or "").strip() else None


def add_workdays(d, n):
    """n روز کاری بعد از d؛ جمعه تعطیل است."""
    while n > 0:
        d += dt.timedelta(days=1)
        if d.weekday() != 4:
            n -= 1
    return d


def jmonth(d):
    j = jdatetime.date.fromgregorian(date=d)
    return j.year, j.month


def add_months(y, m, n):
    k = y * 12 + (m - 1) + n
    return k // 12, k % 12 + 1


MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]


def month_label(y, m):
    return f"{MONTHS[m - 1]} {jdate.fa(y)}"


# ---------------------------------------------------------------- سفارش خرید (از استعلام تأییدشده)
def create_order(q: Inquiry):
    r = q.request
    o, made = PurchaseOrder.objects.get_or_create(request=r, defaults={"inquiry": q, "number": _next(PurchaseOrder), "order_date": q.decision_date or jdate.today()})
    if made:
        FollowUp.objects.create(order=o, stage=PurchaseOrder.Stage.ORDERED, user=q.decided_by or r.created_by,
                                note=f"سفارش به {q.supplier.name} با فی {q.unit_price:,} ریال، {q.payment_title}")
    return o


def visible_orders(user):
    qs = PurchaseOrder.objects.select_related("request__item", "request__assignee", "inquiry__supplier")
    return qs if is_manager(user) else qs.filter(request__assignee=user)


def _can_order(user, o):
    if not (is_manager(user) or o.request.assignee_id == user.id):
        raise Invalid("این سفارش به شما سپرده نشده است.")


@transaction.atomic
def add_followup(user, o, data):
    _can_order(user, o)
    if not o.is_open:
        raise Invalid("این سفارش بسته است.")
    stage = data.get("stage") or ""
    if stage and stage not in PurchaseOrder.Stage.values:
        raise Invalid("مرحله نامعتبر است.")
    note = text(data.get("note"), 500)
    nxt = parse_dt(data.get("next_due"), "پیگیری بعدی") if (data.get("next_due") or "").strip() else None
    rq = number(data.get("received_qty"), "مقدار رسیده", allow_zero=True) if (data.get("received_qty") or "").strip() else None
    basis = opt_date(data.get("basis_date"), "تاریخ شروع شمارش تحویل")
    if not (stage or note or nxt or basis):
        raise Invalid("مرحله، یادداشت یا ددلاین پیگیری بعدی را وارد کنید.")
    if basis:
        o.basis_date = basis
        o.expected_date = add_workdays(basis, o.inquiry.delivery_workdays)
    if rq is not None:
        o.received_qty = rq
    if stage:
        o.stage = stage
        if stage == PurchaseOrder.Stage.RECEIVED:
            o.received_date = jdate.today()
            o.received_qty = rq if rq is not None else o.request.quantity
    o.save()
    FollowUp.objects.create(order=o, stage=stage, note=note, next_due=nxt, received_qty=rq, user=user)
    pending = Reminder.objects.filter(kind="order", object_id=o.id, status__in=("pending", "fired"))
    if stage in (PurchaseOrder.Stage.RECEIVED, PurchaseOrder.Stage.CANCELLED):
        pending.update(status="done", done_at=timezone.now())
    elif nxt:
        pending.filter(user=user).update(status="cancelled")
        Reminder.objects.create(user=user, kind="order", object_id=o.id, due_at=nxt, link=f"/orders/{o.id}/",
                                title=f"پیگیری سفارش {o.number}: {o.request.item.name} · {o.inquiry.supplier.name}")
    return o


def delay_days(o):
    if not o.expected_date or not o.is_open:
        return None
    return (jdate.today() - o.expected_date).days


# ---------------------------------------------------------------- یادآوری
def save_reminder(user, data, r=None):
    r = r or Reminder(user=user, kind="manual")
    r.title = text(data.get("title"), 200, "عنوان", True)
    r.due_at = parse_dt(data.get("due_at"), "زمان یادآوری")
    rep = data.get("repeat") or ""
    if rep not in Reminder.Repeat.values:
        raise Invalid("تکرار نامعتبر است.")
    r.repeat, r.status, r.fired_at = rep, "pending", None
    r.save()
    return r


def _advance(r):
    if r.repeat == "daily":
        return r.due_at + dt.timedelta(days=1)
    if r.repeat == "weekly":
        return r.due_at + dt.timedelta(days=7)
    if r.repeat == "monthly":
        loc = timezone.localtime(r.due_at)
        j = jdatetime.datetime.fromgregorian(datetime=loc.replace(tzinfo=None))
        y, m = add_months(j.year, j.month, 1)
        day = min(j.day, 31 if m <= 6 else 30 if m <= 11 else 29)
        return timezone.make_aware(jdatetime.datetime(y, m, day, j.hour, j.minute).togregorian())
    return None


def reminder_done(user, r):
    if r.user_id != user.id:
        raise Invalid("این یادآوری مال شما نیست.")
    nxt = _advance(r)
    if nxt:
        Reminder.objects.create(user=r.user, title=r.title, due_at=nxt, repeat=r.repeat, link=r.link, kind=r.kind, object_id=r.object_id)
    r.status, r.done_at = "done", timezone.now()
    r.save(update_fields=["status", "done_at"])


def reminder_snooze(user, r, minutes):
    if r.user_id != user.id:
        raise Invalid("این یادآوری مال شما نیست.")
    minutes = number(minutes, "دقیقه", integer=True, lo=5, hi=60 * 24 * 7)
    r.due_at, r.status, r.fired_at = timezone.now() + dt.timedelta(minutes=minutes), "pending", None
    r.save(update_fields=["due_at", "status", "fired_at"])


def fire_due(user):
    """هر بار که برنامه هشدارها را می‌پرسد: یادآوری‌های موعدرسیده‌ی این کاربر اعلان می‌شوند (سر ساعت، با تأخیر حداکثر ۳۰ ثانیه)."""
    now = timezone.now()
    due = list(Reminder.objects.filter(user=user, status="pending", due_at__lte=now))
    for r in due:
        r.status, r.fired_at = "fired", now
        r.save(update_fields=["status", "fired_at"])
        Notification.objects.create(user=user, text=f"⏰ {r.title}", link=r.link or "/reminders/")
    return len(due)


def open_reminders(user):
    return Reminder.objects.filter(user=user, status="fired").order_by("due_at")


# ---------------------------------------------------------------- نمونه و آزمون
def _tests(data):
    out = []
    for name, res, std, ok in zip(data.getlist("test_name"), data.getlist("test_result"), data.getlist("test_standard"),
                                  data.getlist("test_ok") + [""] * 20):
        name = (name or "").strip()[:80]
        if name:
            out.append({"name": name, "result": (res or "").strip()[:60], "standard": (std or "").strip()[:60], "ok": ok == "1"})
    return out[:20]


def save_sample(user, data, s=None):
    from . import testing
    s = s or Sample(created_by=user)
    s.code = text(data.get("code"), 60, "کد نمونه", True)
    if Sample.objects.filter(code=s.code).exclude(pk=s.pk).exists():
        raise Invalid("این کد نمونه قبلاً ثبت شده است.")
    s.received_date = date(data.get("received_date"), "تاریخ دریافت")
    name = text(data.get("supplier"), 200, "تأمین‌کننده", True)
    s.supplier = Supplier.objects.filter(name=name).first() or Supplier.objects.create(name=name)
    from .models import QcProduct
    s.qc_product = QcProduct.objects.filter(pk=int(data["qc_product"])).select_related("item", "qc_group").first() \
        if str(data.get("qc_product") or "").isdigit() else None
    code = jdate.latin(data.get("item_code") or "")
    s.item = Item.objects.filter(code=code).first() if code else (s.qc_product.item if s.qc_product else None)
    if code and s.item is None:
        raise Invalid("این کد کالا پیدا نشد. کد را درست کنید یا خالی بگذارید.")
    s.title = text(data.get("title") or (s.qc_product.name if s.qc_product else ""), 200, "نام نمونه", True)
    if s.qc_product is None and s.item is None and not data.get("profile"):
        raise Invalid("محصول را از فهرست انتخاب کنید.")
    s.profile = TestProfile.objects.filter(key=data.get("profile") or "", active=True).first()
    s.category = (s.qc_product.sub if s.qc_product else s.profile.title if s.profile else "")[:80]
    s.brand = text(data.get("brand"), 80)
    s.note = text(data.get("note"), 500)
    s.answers = testing.read_answers(s.profile, data)
    from . import qc
    if "qc_group" in data:
        s.qc_group = QcGroup.objects.filter(key=data.get("qc_group") or "", active=True).first()
    if s.qc_group is None and s.qc_product:
        s.qc_group = s.qc_product.qc_group
    s.pre_checks = qc.read_pre(s.qc_group, data)
    s.qc_results = qc.read_post(s.qc_group, data)
    res = data.get("result") or ""
    if res not in Sample.Result.values:
        raise Invalid("نتیجه نامعتبر است.")
    if res and res != s.result:
        s.result_date = jdate.today()
    s.result = res
    s.save()
    if s.item and not s.item.test_profile_id:  # از این به بعد این کالا همین آزمون‌ها را می‌گیرد
        Item.objects.filter(pk=s.item.pk).update(test_profile=s.profile)
    if s.item and s.qc_group_id and s.pre_checks and not s.item.qc_group_id:
        Item.objects.filter(pk=s.item.pk).update(qc_group=s.qc_group)
    return s


def recent_samples(profile, exclude=None, n=8):
    qs = Sample.objects.filter(profile=profile).select_related("supplier").order_by("-received_date", "-id")
    if exclude:
        qs = qs.exclude(pk=exclude)
    return list(qs[:n])


# ---------------------------------------------------------------- ورود بار
@transaction.atomic
def save_inbound(user, data, inb=None):
    if inb is not None and inb.stage == Inbound.Stage.DECIDED:
        raise Invalid("ورود بارِ تأییدشده قابل ویرایش نیست.")
    if inb is None:
        o = PurchaseOrder.objects.filter(pk=int(data.get("order") or 0)).select_related("request__item", "inquiry__supplier").first() \
            if str(data.get("order") or "").isdigit() else None
        if o:
            item, sup, ordered = o.request.item, o.inquiry.supplier, o.request.quantity - o.received_qty
        else:
            item = find_item(data.get("item_code"), "یک سفارش خرید انتخاب کنید یا کد کالا را بزنید.")
            name = text(data.get("supplier"), 200, "تأمین‌کننده", True)
            sup = Supplier.objects.filter(name=name).first() or Supplier.objects.create(name=name)
            ordered = number(data.get("ordered_qty"), "مقدار سفارش")
        inb = Inbound(number=_next(Inbound), order=o, item=item, supplier=sup, ordered_qty=max(D0, ordered), created_by=user)
    inb.expected_date = opt_date(data.get("expected_date"), "تاریخ ورود پیش‌بینی") if "expected_date" in data else inb.expected_date
    if (data.get("arrived_at") or "").strip():
        inb.arrived_at = parse_dt(data["arrived_at"], "زمان رسیدن")
    for f, label in (("gross_qty", "وزن ناخالص"), ("net_qty", "وزن خالص")):
        if f in data:
            setattr(inb, f, number(data.get(f), label, allow_zero=True) if (data.get(f) or "").strip() else None)
    if "damaged_qty" in data:
        inb.damaged_qty = number(data.get("damaged_qty"), "ضایعات", allow_zero=True) if (data.get("damaged_qty") or "").strip() else D0
    if inb.net_qty is not None and inb.damaged_qty > inb.net_qty:
        raise Invalid("ضایعات از وزن خالص بیشتر است.")
    for f, n in (("package_type", 60), ("batch_no", 60), ("visual_note", 300)):
        if f in data:
            setattr(inb, f, text(data.get(f), n))
    if "package_count" in data:
        inb.package_count = number(data["package_count"], "تعداد بسته", integer=True, allow_zero=True) if (data.get("package_count") or "").strip() else None
    inb.scale = data.get("scale") == "1"
    for f in ("production_date", "expiry_date"):
        if f in data:
            setattr(inb, f, opt_date(data.get(f), "تاریخ"))
    if inb.production_date and inb.expiry_date and inb.expiry_date <= inb.production_date:
        raise Invalid("تاریخ انقضا باید بعد از تاریخ تولید باشد.")
    if "visual_ok" in data:
        inb.visual_ok = {"1": True, "0": False}.get(data.get("visual_ok"))
    if "test_name" in data:
        inb.tests = _tests(data)
    from . import qc
    if "qc_group" in data:
        inb.qc_group = QcGroup.objects.filter(key=data.get("qc_group") or "", active=True).first()
        inb.qc_results = qc.read_post(inb.qc_group, data)
        res = data.get("lab_result") or ""
        inb.lab_result = res if res in ("pass", "fail", "conditional") else ""
        inb.lab_inspector = text(data.get("lab_inspector"), 80)
        inb.lab_date = opt_date(data.get("lab_date"), "تاریخ آزمون") if (data.get("lab_date") or "").strip() else inb.lab_date
        inb.lab_note = text(data.get("lab_note"), 500)
        if inb.lab_result and not inb.lab_date:
            inb.lab_date = jdate.today()
        if inb.lab_result in ("fail", "conditional") and not inb.lab_note:
            raise Invalid("برای نتیجه‌ی مردود یا مشروط، «توضیحات و اقدام اصلاحی» را بنویسید.")
    elif inb.qc_group_id is None:
        inb.qc_group = qc.guess(inb.item)[0]
    stage = 1
    if inb.arrived_at and inb.net_qty is not None:
        stage = 2
    if stage == 2 and inb.visual_ok is not None:
        stage = 3
    if stage == 3 and inb.lab_result:
        stage = 4
    inb.stage = stage
    inb.save()
    if inb.qc_group_id and inb.qc_results and not inb.item.qc_group_id:  # از این به بعد همین گروه برای این کالا
        Item.objects.filter(pk=inb.item_id).update(qc_group=inb.qc_group)
    return inb


@transaction.atomic
def decide_inbound(user, inb, decision, note):
    if not is_manager(user):
        raise Invalid("تأیید نهایی ورود بار با مدیر است.")
    if inb.stage == Inbound.Stage.DECIDED:
        raise Invalid("این بار قبلاً تعیین تکلیف شده است.")
    if inb.arrived_at is None or inb.net_qty is None:
        raise Invalid("اول زمان رسیدن و وزن خالص را ثبت کنید.")
    if decision not in ("accepted", "concession", "returned"):
        raise Invalid("تصمیم را انتخاب کنید.")
    note = text(note, 300)
    if decision != "accepted" and not note:
        raise Invalid("برای ارفاق یا مرجوعی، توضیح لازم است.")
    if decision == "accepted" and inb.lab_result == "fail":
        raise Invalid("نتیجه‌ی آزمون این محموله «مردود» است؛ مجوز ارفاقی یا مرجوعی را انتخاب کنید.")
    if decision == "accepted" and any(not t.get("ok") for t in inb.tests):
        raise Invalid("آزمونی خارج از حد است؛ ارفاق یا مرجوعی را انتخاب کنید.")
    inb.decision, inb.decision_note, inb.decided_by, inb.decided_at, inb.stage = decision, note, user, timezone.now(), Inbound.Stage.DECIDED
    inb.save()
    owner = inb.order.request.assignee if inb.order else inb.item.default_assignee
    defect = None
    if inb.damaged_qty > 0 or decision == "returned":
        defect = Defect.objects.create(number=_next(Defect), date=jdate.today(), item=inb.item, supplier=inb.supplier, inbound=inb,
                                       reporter=display_name(user), cause=Defect.Cause.QUALITY if decision == "returned" else Defect.Cause.TORN,
                                       problem=note or inb.visual_note or "خرابی هنگام ورود بار", total_qty=inb.net_qty,
                                       damaged_qty=inb.net_qty if decision == "returned" else inb.damaged_qty, owner=owner,
                                       status=Defect.Status.RETURNED if decision == "returned" else Defect.Status.OPEN, created_by=user)
        if owner:
            notify([owner], f"پرونده‌ی خرابی {defect.number}: {inb.item.name} از {inb.supplier.name}", f"/defects/{defect.id}/")
    if decision == "returned":
        StockReturn.objects.create(number=_next(StockReturn), date=jdate.today(), kind=StockReturn.Kind.TO_SUPPLIER, item=inb.item,
                                   quantity=inb.net_qty, supplier=inb.supplier, defect=defect, reason=note, created_by=user)
    elif inb.order:
        o = inb.order
        o.received_qty += inb.net_qty - inb.damaged_qty
        full = o.received_qty >= o.request.quantity
        o.stage = PurchaseOrder.Stage.RECEIVED if full else PurchaseOrder.Stage.PARTIAL
        if full:
            o.received_date = jdate.today()
            Reminder.objects.filter(kind="order", object_id=o.id, status__in=("pending", "fired")).update(status="done", done_at=timezone.now())
        o.save()
        FollowUp.objects.create(order=o, stage=o.stage, received_qty=inb.net_qty, user=user, note=f"ورود بار {inb.number}: {inb.get_decision_display()}")
    return inb


# ---------------------------------------------------------------- خرابی، مرجوعی، برون‌سپاری
def save_defect(user, data):
    item = find_item(data.get("item_code"))
    name = (data.get("supplier") or "").strip()
    sup = (Supplier.objects.filter(name=name).first() or Supplier.objects.create(name=name[:200])) if name else None
    cause = data.get("cause") or "other"
    if cause not in Defect.Cause.values:
        raise Invalid("علت نامعتبر است.")
    total = number(data.get("total_qty"), "مقدار کل", allow_zero=True) if (data.get("total_qty") or "").strip() else D0
    bad = number(data.get("damaged_qty"), "مقدار خراب", allow_zero=True) if (data.get("damaged_qty") or "").strip() else D0
    if total and bad > total:
        raise Invalid("مقدار خراب از مقدار کل بیشتر است.")
    loss = number(data.get("loss_amount"), "خسارت", integer=True, allow_zero=True) if (data.get("loss_amount") or "").strip() else 0
    try:
        owner = User.objects.get(pk=int(data.get("owner"))) if (data.get("owner") or "").isdigit() else item.default_assignee
    except User.DoesNotExist:
        owner = item.default_assignee
    d = Defect.objects.create(number=_next(Defect), date=date(data.get("date") or jdate.today_str(), "تاریخ"), item=item, supplier=sup,
                              reporter=text(data.get("reporter"), 80), cause=cause, problem=text(data.get("problem"), 500, "شرح مشکل", True),
                              total_qty=total, damaged_qty=bad, loss_amount=loss, owner=owner, created_by=user)
    if owner and owner != user:
        notify([owner], f"پرونده‌ی خرابی {d.number}: {item.name}", f"/defects/{d.id}/")
    return d


def defect_action(user, d, note, next_due):
    if d.status == Defect.Status.CLOSED:
        raise Invalid("پرونده بسته است.")
    nd = parse_dt(next_due, "ددلاین") if (next_due or "").strip() else None
    DefectAction.objects.create(defect=d, note=text(note, 500, "اقدام", True), next_due=nd, user=user)
    if d.status == Defect.Status.OPEN:
        d.status = Defect.Status.FOLLOWING
        d.save(update_fields=["status"])
    if nd:
        Reminder.objects.filter(kind="defect", object_id=d.id, user=user, status="pending").update(status="cancelled")
        Reminder.objects.create(user=user, kind="defect", object_id=d.id, due_at=nd, link=f"/defects/{d.id}/",
                                title=f"پیگیری خرابی {d.number}: {d.item.name}")


def close_defect(user, d, note=""):
    if d.status == Defect.Status.CLOSED:
        raise Invalid("پرونده بسته است.")
    if (note or "").strip():
        DefectAction.objects.create(defect=d, note=text(note, 500), user=user)
    d.status = Defect.Status.CLOSED
    d.save(update_fields=["status"])
    Reminder.objects.filter(kind="defect", object_id=d.id, status__in=("pending", "fired")).update(status="done", done_at=timezone.now())


def save_return(user, data):
    kind = data.get("kind")
    if kind not in StockReturn.Kind.values:
        raise Invalid("نوع مرجوعی را انتخاب کنید.")
    item = find_item(data.get("item_code"))
    sup = None
    if kind == StockReturn.Kind.TO_SUPPLIER:
        name = text(data.get("supplier"), 200, "تأمین‌کننده", True)
        sup = Supplier.objects.filter(name=name).first() or Supplier.objects.create(name=name)
    return StockReturn.objects.create(number=_next(StockReturn), date=date(data.get("date") or jdate.today_str(), "تاریخ"), kind=kind,
                                      item=item, quantity=number(data.get("quantity"), "مقدار"), supplier=sup,
                                      reason=text(data.get("reason"), 300, "علت", True), created_by=user)


def set_return(user, r, status):
    if not is_manager(user):
        raise Invalid("تأیید مرجوعی با مدیر است.")
    if r.status != "pending" or status not in ("done", "cancelled"):
        raise Invalid("این مرجوعی قبلاً تعیین تکلیف شده است.")
    r.status = status
    r.save(update_fields=["status"])


def save_job(user, data, job=None):
    kind = data.get("kind")
    if kind not in OutsourceJob.Kind.values:
        raise Invalid("نوع کار را انتخاب کنید.")
    item = find_item(data.get("item_code"))
    name = text(data.get("contractor"), 200, "پیمانکار", True)
    j = job or OutsourceJob(number=_next(OutsourceJob), created_by=user)
    j.kind, j.item_sent = kind, item
    j.contractor = Supplier.objects.filter(name=name).first() or Supplier.objects.create(name=name)
    j.qty_sent = number(data.get("qty_sent"), "مقدار ارسالی")
    j.sent_date = date(data.get("sent_date"), "تاریخ ارسال")
    j.qty_received = number(data.get("qty_received"), "مقدار دریافتی", allow_zero=True) if (data.get("qty_received") or "").strip() else None
    j.received_date = opt_date(data.get("received_date"), "تاریخ دریافت")
    if j.qty_received is not None and j.qty_received > j.qty_sent:
        raise Invalid("مقدار دریافتی از ارسالی بیشتر است.")
    j.cost_total = number(data.get("cost_total"), "هزینه", integer=True, allow_zero=True) if (data.get("cost_total") or "").strip() else 0
    j.note = text(data.get("note"), 300)
    j.save()
    return j


# ---------------------------------------------------------------- MRP و نقطه‌ی سفارش
def save_plan(data):
    item = find_item(data.get("item_code"))
    p, _ = ItemPlan.objects.get_or_create(item=item)
    for f, label in (("stock", "موجودی"), ("avg_monthly_use", "میانگین مصرف"), ("max_monthly_use", "حداکثر مصرف"),
                     ("min_order_qty", "حداقل سفارش"), ("pack_size", "مقدار بسته")):
        if (data.get(f) or "").strip():
            setattr(p, f, number(data.get(f), label, allow_zero=True))
    if (data.get("lead_time_days") or "").strip():
        p.lead_time_days = number(data.get("lead_time_days"), "لیدتایم", integer=True, lo=0, hi=365)
    p.pack_title = text(data.get("pack_title"), 20) or p.pack_title
    p.safety_stock = number(data.get("safety_stock"), "ذخیره‌ی اطمینان", allow_zero=True) if (data.get("safety_stock") or "").strip() else None
    if p.max_monthly_use and p.max_monthly_use < p.avg_monthly_use:
        raise Invalid("حداکثر مصرف از میانگین کمتر است.")
    p.stock_date = p.stock_date or jdate.today()
    p.save()
    if (data.get("buyer") or "").isdigit():
        item.default_assignee = buyers().filter(pk=int(data["buyer"])).first() or item.default_assignee
    if data.get("kind") in Item.Kind.values:
        item.kind = data["kind"]
    if "test_profile" in data:
        item.test_profile = TestProfile.objects.filter(key=data.get("test_profile") or "").first()
    if "qc_group" in data:
        item.qc_group = QcGroup.objects.filter(key=data.get("qc_group") or "").first()
    item.save(update_fields=["default_assignee", "kind", "test_profile", "qc_group"])
    return p


def reorder_point(p):
    avg, mx = Decimal(str(p.avg_monthly_use or 0)), Decimal(str(p.max_monthly_use or 0))
    da, dm, lead = avg / 30, (mx or avg) / 30, p.lead_time_days
    safety = p.safety_stock if p.safety_stock is not None else max(D0, (dm - da) * lead)
    return (da * lead + safety).quantize(Decimal("0.001")), safety.quantize(Decimal("0.001"))


def round_up(q, moq, pack):
    if q <= 0:
        return D0
    q = max(q, moq or D0)
    if pack and pack > 0:
        q = Decimal(math.ceil(q / pack)) * pack
    return q.quantize(Decimal("0.001"))


def on_order():
    out = defaultdict(Decimal)
    for o in PurchaseOrder.objects.exclude(stage__in=("received", "cancelled")).select_related("request"):
        out[o.request.item_id] += max(D0, o.request.quantity - o.received_qty)
    for r in Request.objects.filter(status__in=("new", "in_progress", "waiting", "temporary", "rejected")):
        out[r.item_id] += D0  # درخواست باز: مقدار در «درخواست باز» جدا نشان داده می‌شود
    return out


def mrp(months=4, only_short=False, below_rop=False, q="", buyer=None):
    y, m = jmonth(jdate.today())
    keys = [add_months(y, m, i) for i in range(months)]
    bom = defaultdict(list)
    for b in BomLine.objects.all():
        bom[b.product_id].append((b.component_id, b.qty_per_unit))
    needs = defaultdict(lambda: defaultdict(Decimal))

    def explode(item_id, qty, k, depth=0):
        if item_id not in bom or depth > 8:
            needs[item_id][k] += qty
            return
        for comp, f in bom[item_id]:
            explode(comp, qty * f, k, depth + 1)
    for t in Target.objects.all():
        if (t.year, t.month) in keys:
            explode(t.item_id, t.quantity, (t.year, t.month))
    plans = {p.item_id: p for p in ItemPlan.objects.all()}
    ids = set(needs) | set(plans)
    items = {i.id: i for i in Item.objects.filter(id__in=ids).select_related("default_assignee")}
    coming = on_order()
    open_req = set(Request.objects.filter(status__in=("new", "in_progress", "waiting", "temporary", "rejected")).values_list("item_id", flat=True))
    rows = []
    for i in ids:
        it = items.get(i)
        if it is None or (q and q not in it.name and q not in it.code) or (buyer and it.default_assignee_id != buyer):
            continue
        p = plans.get(i) or ItemPlan(item=it)
        rop, safety = reorder_point(p)
        per = [needs[i].get(k, D0).quantize(Decimal("0.001")) for k in keys]
        total = sum(per)
        stock, oo = Decimal(str(p.stock or 0)), coming.get(i, D0)
        short = max(D0, total + safety - stock - oo)
        row = {"item": it, "plan": p, "needs": per, "need_total": total, "stock": stock, "on_order": oo, "rop": rop, "safety": safety,
               "below_rop": rop > 0 and stock < rop, "shortage": short.quantize(Decimal("0.001")),
               "suggested": round_up(short, Decimal(str(p.min_order_qty or 0)), Decimal(str(p.pack_size or 0))), "has_request": i in open_req}
        row["packs"] = int(row["suggested"] / Decimal(str(p.pack_size))) if p.pack_size else None
        if (only_short and short <= 0) or (below_rop and not row["below_rop"]):
            continue
        rows.append(row)
    rows.sort(key=lambda r: (not r["below_rop"], -(r["shortage"] / (r["need_total"] or 1)), r["item"].code))
    return [month_label(*k) for k in keys], rows


# ---------------------------------------------------------------- گزارش کار روزانه
def day_entries(user, day):
    lo = timezone.make_aware(dt.datetime.combine(day, dt.time.min))
    hi = lo + dt.timedelta(days=1)
    t = lambda v: timezone.localtime(v).strftime("%H:%M")  # noqa: E731
    out = []
    for q in Inquiry.objects.filter(created_by=user, created_at__range=(lo, hi)).select_related("request__item", "supplier"):
        out.append({"at": t(q.created_at), "subject": f"درخواست {q.request.number} · {q.request.item.name}", "action": "استعلام قیمت",
                    "result": f"{q.supplier.name}: {q.unit_price:,} ریال، {q.payment_title}", "kind": "inquiry"})
    for r in Request.objects.filter(assignee=user, sent_at__range=(lo, hi)).select_related("item"):
        out.append({"at": t(r.sent_at), "subject": f"درخواست {r.number} · {r.item.name}", "action": "ارسال برای تأیید مدیر", "result": "", "kind": "send"})
    for f in FollowUp.objects.filter(user=user, created_at__range=(lo, hi)).select_related("order__request__item"):
        st = dict(PurchaseOrder.Stage.choices).get(f.stage, "یادداشت")
        out.append({"at": t(f.created_at), "subject": f"سفارش {f.order.number} · {f.order.request.item.name}", "action": st,
                    "result": f.note + (f" · پیگیری بعدی {jdate.fmt_dt(f.next_due)}" if f.next_due else ""), "kind": "followup"})
    for a in DefectAction.objects.filter(user=user, created_at__range=(lo, hi)).select_related("defect__item"):
        out.append({"at": t(a.created_at), "subject": f"خرابی {a.defect.number} · {a.defect.item.name}", "action": "پیگیری خرابی", "result": a.note, "kind": "defect"})
    for r in Reminder.objects.filter(user=user, done_at__range=(lo, hi), status="done"):
        out.append({"at": t(r.done_at), "subject": r.title, "action": "یادآوری انجام شد", "result": "", "kind": "reminder"})
    for q in Inquiry.objects.filter(decided_by=user, decided_at__range=(lo, hi)).select_related("request__item", "supplier"):
        out.append({"at": t(q.decided_at), "subject": f"درخواست {q.request.number} · {q.request.item.name}", "action": f"تصمیم: {q.get_decision_display()}",
                    "result": q.supplier.name, "kind": "decision"})
    out.sort(key=lambda e: e["at"])
    return out


def submit_report(user, day, extra, submit):
    wr, _ = WorkReport.objects.get_or_create(user=user, date=day)
    if wr.submitted_at:
        raise Invalid("گزارش این روز ارسال شده است.")
    if extra is not None:
        wr.extra = extra[:100]
    if submit:
        wr.snapshot, wr.submitted_at = day_entries(user, day), timezone.now()
        notify(managers(), f"{display_name(user)} گزارش کار {jdate.fa(jdate.fmt(day))} را فرستاد.", f"/work-report/?user={user.id}&date={jdate.fmt(day)}")
    wr.save()
    return wr


# ---------------------------------------------------------------- ارزیابی
def _clamp(x):
    return max(0.0, min(1.0, x))


def supplier_scores(d_from, d_to):
    s = Settings.get()
    st = defaultdict(lambda: {"orders": 0, "delivered": 0, "on_time": 0, "late_days": [], "samples": 0, "samples_ok": 0, "net": D0, "bad": D0,
                              "price": [], "spend": 0, "inquiries": 0, "won": 0})
    for o in PurchaseOrder.objects.filter(order_date__range=(d_from, d_to)).select_related("inquiry", "request"):
        x = st[o.inquiry.supplier_id]
        x["orders"] += 1
        x["spend"] += int(o.inquiry.unit_price * o.request.quantity)
        if o.received_date:
            x["delivered"] += 1
            on = not o.expected_date or o.received_date <= o.expected_date
            x["on_time"] += on
            if o.expected_date:
                x["late_days"].append((o.received_date - o.expected_date).days)
    for smp in Sample.objects.filter(received_date__range=(d_from, d_to)).exclude(result=""):
        st[smp.supplier_id]["samples"] += 1
        st[smp.supplier_id]["samples_ok"] += smp.result in ("approved", "conditional")
    for i in Inbound.objects.filter(arrived_at__date__range=(d_from, d_to), net_qty__isnull=False):
        st[i.supplier_id]["net"] += i.net_qty
        st[i.supplier_id]["bad"] += i.damaged_qty
    by_req = defaultdict(list)
    for q in Inquiry.objects.filter(inquiry_date__range=(d_from, d_to)):
        st[q.supplier_id]["inquiries"] += 1
        st[q.supplier_id]["won"] += q.decision == "approved"
        by_req[q.request_id].append(q)
    for qs in by_req.values():
        if len(qs) > 1:
            avg = sum(q.unit_price for q in qs) / len(qs)
            for q in qs:
                st[q.supplier_id]["price"].append((q.unit_price / avg - 1) * 100 if avg else 0)
    names = {x.id: x.name for x in Supplier.objects.filter(id__in=st)}
    out, limit = [], float(s.damage_limit or 2)
    for sid, x in st.items():
        on = x["on_time"] / x["delivered"] if x["delivered"] else None
        ql = x["samples_ok"] / x["samples"] if x["samples"] else None
        dmg = float(x["bad"] * 100 / x["net"]) if x["net"] else None
        pr = sum(x["price"]) / len(x["price"]) if x["price"] else None
        parts = [(s.w_on_time, on), (s.w_quality, ql), (s.w_damage, None if dmg is None else _clamp(1 - dmg / (2 * limit))),
                 (s.w_price, None if pr is None else _clamp(0.5 - pr / 10))]
        w = sum(a for a, v in parts if v is not None)
        out.append({"id": sid, "name": names.get(sid, ""), "orders": x["orders"], "delivered": x["delivered"],
                    "on_time": None if on is None else round(on * 100), "samples": x["samples"], "samples_ok": x["samples_ok"],
                    "damage": None if dmg is None else round(dmg, 2), "price": None if pr is None else round(pr, 1), "spend": x["spend"],
                    "inquiries": x["inquiries"], "won": x["won"],
                    "late": round(sum(x["late_days"]) / len(x["late_days"]), 1) if x["late_days"] else None,
                    "score": round(1 + 3 * sum(a * v for a, v in parts if v is not None) / w, 1) if w else None})
    out.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), -r["spend"]))
    return out


def buyer_scores(d_from, d_to):
    lo = timezone.make_aware(dt.datetime.combine(d_from, dt.time.min))
    hi = timezone.make_aware(dt.datetime.combine(d_to, dt.time.max))
    working = sum(1 for i in range((d_to - d_from).days + 1) if (d_from + dt.timedelta(days=i)).weekday() != 4)
    y, m = jmonth(d_to)
    out = []
    for u in buyers():
        reqs = Request.objects.filter(assignee=u, created_at__range=(lo, hi))
        resp = [(r.sent_at - r.created_at).total_seconds() / 86400 for r in reqs if r.sent_at]
        orders = PurchaseOrder.objects.filter(request__assignee=u, order_date__range=(d_from, d_to))
        delivered = [o for o in orders if o.received_date]
        on = sum(1 for o in delivered if not o.expected_date or o.received_date <= o.expected_date)
        rem = Reminder.objects.filter(user=u, due_at__range=(lo, hi)).exclude(status="cancelled")
        missed = sum(1 for r in rem if r.status == "fired" or (r.status == "done" and r.done_at and r.done_at > r.due_at + dt.timedelta(hours=24)))
        reports = WorkReport.objects.filter(user=u, date__range=(d_from, d_to), submitted_at__isnull=False).count()
        rating = BuyerRating.objects.filter(buyer=u, year=y, month=m).first()
        n_rem = rem.count()
        parts = [(30, on / len(delivered) if delivered else None), (20, _clamp(1 - min(resp) / 10) if resp else None),
                 (20, _clamp(1 - missed / n_rem) if n_rem else None), (15, _clamp(reports / working) if working else None),
                 (15, (rating.score - 1) / 3 if rating else None)]
        w = sum(a for a, v in parts if v is not None)
        out.append({"user": u, "open": Request.objects.filter(assignee=u, status__in=("new", "in_progress", "rejected")).count(),
                    "requests": reqs.count(), "avg_response": round(sum(resp) / len(resp), 1) if resp else None,
                    "orders": orders.count(), "on_time": round(on * 100 / len(delivered)) if delivered else None, "missed": missed,
                    "reports": reports, "working": working, "rating": rating,
                    "score": round(1 + 3 * sum(a * v for a, v in parts if v is not None) / w, 1) if w else None})
    return out


# ---------------------------------------------------------------- داشبورد و گزارش‌ها
def dashboard(user):
    mine = None if is_manager(user) else user
    reqs = Request.objects.all() if mine is None else Request.objects.filter(assignee=mine)
    orders = PurchaseOrder.objects.exclude(stage__in=("received", "cancelled"))
    if mine:
        orders = orders.filter(request__assignee=mine)
    today = jdate.today()
    late = [o for o in orders.select_related("request__item", "inquiry__supplier") if o.expected_date and o.expected_date < today]
    _, rows = mrp(months=3, only_short=True)
    return {
        "k_open": reqs.filter(status__in=("new", "in_progress", "rejected")).count(),
        "k_waiting": reqs.filter(status="waiting").count(),
        "k_late": len(late), "k_short": len(rows),
        "k_samples": Sample.objects.filter(result="").count(),
        "k_inbound": Inbound.objects.exclude(stage=5).count(),
        "k_defects": Defect.objects.exclude(status="closed").count(),
        "urgent": reqs.filter(status__in=("new", "in_progress", "rejected", "waiting")).select_related("item", "assignee").order_by("priority", "need_date")[:8],
        "late": late[:6], "short": rows[:6],
        "load": [{"user": u, "n": Request.objects.filter(assignee=u, status__in=("new", "in_progress", "rejected", "waiting")).count(),
                  "o": PurchaseOrder.objects.filter(request__assignee=u).exclude(stage__in=("received", "cancelled")).count()} for u in buyers()],
        "reminders": open_reminders(user)[:5],
        "events": Notification.objects.filter(user=user)[:6],
    }


def report_data(d_from, d_to, buyer=None, supplier=None):
    y0, m0 = jmonth(d_from)
    y1, m1 = jmonth(d_to)
    keys, k = [], (y0, m0)
    while k <= (y1, m1) and len(keys) < 36:
        keys.append(k)
        k = add_months(*k, 1)
    pr = PurchaseRecord.objects.filter(date__range=(d_from, d_to)).select_related("item")
    inq = Inquiry.objects.filter(inquiry_date__range=(d_from, d_to)).select_related("supplier", "request__item", "request__assignee")
    reqs = Request.objects.filter(created_at__date__range=(d_from, d_to))
    if supplier:
        sname = Supplier.objects.filter(pk=supplier).values_list("name", flat=True).first() or ""
        pr, inq = pr.filter(supplier_name=sname), inq.filter(supplier_id=supplier)
    if buyer:
        inq, reqs = inq.filter(request__assignee_id=buyer), reqs.filter(assignee_id=buyer)
    spend_m, cnt_m, req_m = defaultdict(int), defaultdict(int), defaultdict(int)
    by_sup, by_item, by_unit = defaultdict(int), defaultdict(int), defaultdict(int)
    for p in pr:
        v = int((p.unit_price or 0) * (p.quantity or 0))
        spend_m[jmonth(p.date)] += v
        cnt_m[jmonth(p.date)] += 1
        by_sup[p.supplier_name] += v
        by_item[p.item_id] += v
        by_unit[(p.item.code[:4] if p.item.code else "?")] += v
    for r in reqs:
        req_m[jmonth(timezone.localdate(r.created_at))] += 1
    monthly = [{"label": month_label(*k), "spend": spend_m.get(k, 0), "purchases": cnt_m.get(k, 0), "requests": req_m.get(k, 0)} for k in keys]
    groups_name = {"1000": "چای", "1001": "مواد اولیه", "1002": "ملزومات و بسته‌بندی", "2000": "نیمه‌ساخته", "3000": "محصول", "4000": "کالای ساخته‌شده"}
    tot = sum(by_unit.values())
    groups = [{"name": groups_name.get(g, f"گروه {g}"), "pct": round(v * 100 / tot, 1) if tot else 0, "amount": v} for g, v in sorted(by_unit.items(), key=lambda x: -x[1])][:7]
    top = [{"name": n, "value": v} for n, v in sorted(by_sup.items(), key=lambda x: -x[1])[:10]]
    trend = []
    for item_id, _ in sorted(by_item.items(), key=lambda x: -x[1])[:3]:
        pts = defaultdict(list)
        name = ""
        for p in pr:
            if p.item_id == item_id and p.unit_price:
                pts[jmonth(p.date)].append(p.unit_price)
                name = p.item.name
        trend.append({"name": name[:30], "values": [int(sum(pts[k]) / len(pts[k])) if pts.get(k) else None for k in keys]})
    sups = supplier_scores(d_from, d_to)
    causes = defaultdict(int)
    for d in Defect.objects.filter(date__range=(d_from, d_to)):
        causes[d.get_cause_display()] += 1
    pareto, cum, nd = [], 0, sum(causes.values())
    for name, n in sorted(causes.items(), key=lambda x: -x[1]):
        cum += n
        pareto.append({"name": name, "count": n, "cum": round(cum * 100 / nd)})
    dm = defaultdict(lambda: [D0, D0])
    for i in Inbound.objects.filter(arrived_at__date__range=(d_from, d_to), net_qty__isnull=False):
        k = jmonth(timezone.localdate(i.arrived_at))
        dm[k][0] += i.damaged_qty
        dm[k][1] += i.net_qty
    damage = [float(round(dm[k][0] * 100 / dm[k][1], 2)) if dm[k][1] else None for k in keys]
    samp = defaultdict(lambda: [0, 0, 0, 0])
    for s in Sample.objects.filter(received_date__range=(d_from, d_to)):
        idx = {"approved": 0, "conditional": 1, "temporary": 1, "rejected": 2, "": 3}[s.result]
        samp[s.category or "سایر"][idx] += 1
    today = jdate.today()
    buckets = [("کمتر از ۷ روز", 0, 7), ("۷ تا ۱۴", 7, 14), ("۱۴ تا ۳۰", 14, 30), ("۳۰ تا ۶۰", 30, 60), ("بیش از ۶۰", 60, 99999)]
    open_o = list(PurchaseOrder.objects.exclude(stage__in=("received", "cancelled")))
    aging = [{"name": n, "count": sum(1 for o in open_o if a <= (today - o.order_date).days < b)} for n, a, b in buckets]
    pay = defaultdict(int)
    for q in inq:
        pay[q.payment_title if q.payment_type != "daily" else "روزانه"] += 1
    basis = defaultdict(int)
    for q in inq:
        basis[q.get_delivery_basis_display()] += 1
    weeks = []
    for w in range(7, -1, -1):
        lo = timezone.make_aware(dt.datetime.combine(today - dt.timedelta(days=(today.weekday() + 2) % 7 + 7 * w), dt.time.min))
        hi = lo + dt.timedelta(days=7)
        rs = Reminder.objects.filter(due_at__gte=lo, due_at__lt=hi).exclude(status="cancelled")
        if buyer:
            rs = rs.filter(user_id=buyer)
        a = b = c = 0
        for r in rs:
            if r.status == "done" and r.done_at and r.done_at <= r.due_at + dt.timedelta(hours=1):
                a += 1
            elif r.status == "done":
                b += 1
            elif r.due_at < timezone.now():
                c += 1
        weeks.append({"label": jdate.fa(jdate.fmt(timezone.localdate(lo))[5:]), "on": a, "late": b, "missed": c})
    months, rows = mrp(months=4)
    cover = []
    for r in sorted(rows, key=lambda r: -r["need_total"])[:10]:
        avail, days = r["stock"] + r["on_order"], []
        for need in r["needs"]:
            per_day = need / 30
            days.append(int(min(avail / per_day, 999)) if per_day > 0 else None)
            avail = max(D0, avail - need)
        cover.append({"name": r["item"].name[:30], "lead": r["plan"].lead_time_days, "days": days})
    resp = defaultdict(list)
    for r in reqs.filter(sent_at__isnull=False).select_related("assignee"):
        resp[display_name(r.assignee)].append((r.sent_at - r.created_at).total_seconds() / 86400)
    decided = inq.exclude(decision="")
    dec = {k: decided.filter(decision=k).count() for k in ("approved", "temporary", "rejected")}
    spend = sum(spend_m.values())
    return {
        "months": [month_label(*k) for k in keys], "monthly": monthly, "groups": groups, "top": top, "trend": trend, "sups": sups,
        "pareto": pareto, "damage": damage, "samples": [{"name": n, "values": v} for n, v in samp.items()], "aging": aging,
        "pay": sorted(pay.items(), key=lambda x: -x[1]), "basis": sorted(basis.items(), key=lambda x: -x[1]), "weeks": weeks,
        "cover": cover, "cover_months": months, "buyers": buyer_scores(d_from, d_to), "decisions": dec,
        "response": [{"name": n, "value": round(sum(v) / len(v), 1)} for n, v in resp.items()],
        "kpi": {"spend": spend, "purchases": pr.count(), "requests": reqs.count(), "inquiries": inq.count(),
                "approval": round(dec["approved"] * 100 / max(1, sum(dec.values()))) if sum(dec.values()) else None,
                "open_orders": len(open_o),
                "on_time": round(sum((r["on_time"] or 0) * r["delivered"] for r in sups) / max(1, sum(r["delivered"] for r in sups) or 1))
                if any(r["delivered"] for r in sups) else None,
                "damage": round(float(sum((v[0] for v in dm.values()), D0) * 100 / sum((v[1] for v in dm.values()), D0)), 2)
                if sum((v[1] for v in dm.values()), D0) else None, "limit": float(Settings.get().damage_limit)},
    }


# ---------------------------------------------------------------- عکس خرابی و مرجوعی
MAX_PHOTOS, MAX_PHOTO_BYTES, MAX_SIDE = 12, 20 * 1024 * 1024, 1600


def save_photos(user, files, defect=None, stock_return=None):
    """Re-encodes each picture as JPEG (max 1600 px). Re-encoding drops EXIF, so the phone's GPS location is not kept."""
    from io import BytesIO

    from django.core.files.base import ContentFile
    from PIL import Image, ImageOps, UnidentifiedImageError

    files = [f for f in files if f and f.size]
    if not files:
        return 0
    have = Photo.objects.filter(defect=defect, stock_return=stock_return).count()
    if have + len(files) > MAX_PHOTOS:
        raise Invalid(f"حداکثر {jdate.fa(MAX_PHOTOS)} عکس برای هر پرونده.")
    done = 0
    for f in files:
        if f.size > MAX_PHOTO_BYTES:
            raise Invalid(f"عکس «{f.name[:40]}» بیشتر از ۲۰ مگابایت است.")
        try:
            img = Image.open(f)
            img.load()
            img = ImageOps.exif_transpose(img)
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            raise Invalid(f"فایل «{f.name[:40]}» عکس نیست یا خراب است. فقط عکس (JPG، PNG، HEIC تبدیل‌شده) بفرستید.")
        if img.mode not in ("RGB", "L"):
            bg = Image.new("RGB", img.size, "white")
            bg.paste(img, mask=img.getchannel("A") if "A" in img.getbands() else None)
            img = bg
        img.thumbnail((MAX_SIDE, MAX_SIDE))
        buf = BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=85, optimize=False)
        p = Photo(defect=defect, stock_return=stock_return, uploaded_by=user, width=img.width, height=img.height)
        p.image.save("photo.jpg", ContentFile(buf.getvalue()), save=False)
        p.save()
        done += 1
    return done


def delete_photo(user, photo):
    if not (is_manager(user) or photo.uploaded_by_id == user.id):
        raise Invalid("فقط کسی که عکس را گذاشته یا مدیر می‌تواند آن را پاک کند.")
    photo.image.delete(save=False)
    photo.delete()
