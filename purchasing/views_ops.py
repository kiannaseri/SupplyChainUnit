"""Pages after stage 1: dashboard, MRP, inquiries, orders, samples, inbound, defects and returns, outsourcing, suppliers,
evaluation, work report, reminders, reports."""
import datetime as dt

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import jdate, ops
from . import services as s
from .models import (BuyerRating, Defect, Inbound, Inquiry, Item, OutsourceJob, PurchaseOrder, PurchaseRecord, Reminder, Sample, Settings, StockReturn,
                     Supplier)
from .views import manager_only


def _run(request, fn, ok=None):
    try:
        out = fn()
        if ok:
            messages.success(request, ok)
        return out, None
    except s.Invalid as e:
        messages.error(request, str(e))
        return None, e


def _range(request, days=365):
    try:
        to = jdate.parse(request.GET["to"]) if request.GET.get("to") else jdate.today()
        fr = jdate.parse(request.GET["from"]) if request.GET.get("from") else to - dt.timedelta(days=days)
    except ValueError:
        messages.error(request, "تاریخ بازه نامعتبر است؛ بازه‌ی پیش‌فرض نشان داده شد.")
        to = jdate.today()
        fr = to - dt.timedelta(days=days)
    return fr, to


def _suppliers():
    return Supplier.objects.values_list("name", flat=True)[:3000]


# ---------------------------------------------------------------- داشبورد
@login_required
def dashboard(request):
    return render(request, "purchasing/dashboard.html", ops.dashboard(request.user))


# ---------------------------------------------------------------- MRP و پارامترها
@login_required
def mrp_page(request):
    g = request.GET
    months = int(g.get("months") or 4) if (g.get("months") or "4").isdigit() else 4
    months = min(max(months, 1), 12)
    buyer = int(g["buyer"]) if (g.get("buyer") or "").isdigit() else None
    labels, rows = ops.mrp(months=months, only_short=g.get("short", "1") == "1", below_rop=g.get("rop") == "1", q=(g.get("q") or "")[:50], buyer=buyer)
    return render(request, "purchasing/mrp.html", {"labels": labels, "rows": rows[:400], "total": len(rows), "months": months,
                                                   "buyers": s.buyers(), "g": g, "month_opts": [1, 2, 3, 4, 6, 12]})


@manager_only
def plan_page(request):
    if request.method == "POST":
        _run(request, lambda: ops.save_plan(request.POST), "پارامترهای کالا ذخیره شد.")
        return redirect(f"/mrp/plan/?code={request.POST.get('item_code', '')}")
    code = jdate.latin(request.GET.get("code") or "")
    item = Item.objects.filter(code=code).select_related("plan").first() if code else None
    plan = getattr(item, "plan", None) if item else None
    return render(request, "purchasing/plan.html", {"item": item, "plan": plan, "buyers": s.buyers(), "code": code,
                                                    "rop": ops.reorder_point(plan) if plan else None})


# ---------------------------------------------------------------- استعلام قیمت (همه‌ی استعلام‌ها)
@login_required
def inquiries_page(request):
    qs = Inquiry.objects.select_related("supplier", "request__item", "request__assignee").order_by("-inquiry_date", "-id")
    if not s.is_manager(request.user):
        qs = qs.filter(request__assignee=request.user)
    st = request.GET.get("decision", "")
    if st in ("approved", "rejected", "temporary"):
        qs = qs.filter(decision=st)
    elif st == "pending":
        qs = qs.filter(decision="")
    q = (request.GET.get("q") or "").strip()[:50]
    if q:
        qs = qs.filter(Q(request__item__name__icontains=q) | Q(supplier__name__icontains=q) | Q(request__item__code__icontains=jdate.latin(q)))
    return render(request, "purchasing/inquiries.html", {"rows": qs[:300], "decision": st, "q": q})


# ---------------------------------------------------------------- سفارش خرید و پیگیری
@login_required
def orders_page(request, pk=None):
    qs = ops.visible_orders(request.user)
    st = request.GET.get("status", "open")
    rows = [o for o in qs if (st == "all") or (st == "open" and o.is_open) or (st == "done" and not o.is_open)]
    q = (request.GET.get("q") or "").strip()
    if q:
        rows = [o for o in rows if q in o.request.item.name or q in o.inquiry.supplier.name or jdate.latin(q) == str(o.number)]
    for o in rows:
        o.delay = ops.delay_days(o)
    rows.sort(key=lambda o: (o.delay is None, -(o.delay or 0)))
    cur = get_object_or_404(qs, pk=pk) if pk else None
    if cur and request.method == "POST":
        _, err = _run(request, lambda: ops.add_followup(request.user, cur, request.POST), "پیگیری ثبت شد.")
        if not err:
            return redirect(f"/orders/{cur.id}/")
    ctx = {"rows": rows, "status": st, "q": q, "cur": cur}
    if cur:
        cur.delay = ops.delay_days(cur)
        stages = [c for c in PurchaseOrder.Stage.choices if c[0] != "cancelled"]
        idx = [v for v, _ in stages].index(cur.stage) if cur.stage in dict(stages) else 0
        ctx.update({"stages": [(v, t, i < idx, i == idx) for i, (v, t) in enumerate(stages)], "log": cur.followups.select_related("user"),
                    "quotes": cur.request.inquiries.select_related("supplier"), "default_due": jdate.today_str() + " 10:00",
                    "stage_choices": PurchaseOrder.Stage.choices, "inbounds": cur.inbounds.all()})
    return render(request, "purchasing/orders.html", ctx)


# ---------------------------------------------------------------- نمونه و آزمون
@login_required
def samples_page(request, pk=None):
    cur = get_object_or_404(Sample, pk=pk) if pk else None
    if request.method == "POST":
        smp, err = _run(request, lambda: ops.save_sample(request.user, request.POST, cur), "نمونه ذخیره شد.")
        if not err:
            return redirect("/samples/")
    qs = Sample.objects.select_related("supplier", "item")
    r = request.GET.get("result", "all")
    if r in ("", "approved", "conditional", "temporary", "rejected") and "result" in request.GET:
        qs = qs.filter(result=r)
    q = (request.GET.get("q") or "").strip()[:50]
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(code__icontains=q) | Q(supplier__name__icontains=q) | Q(category__icontains=q))
    stats = Sample.objects.values("result").annotate(n=Count("id"))
    return render(request, "purchasing/samples.html", {"rows": qs[:300], "cur": cur, "q": q, "result": r, "results": Sample.Result.choices,
                                                        "stats": {x["result"]: x["n"] for x in stats}, "suppliers": _suppliers(),
                                                        "next_code": f"R-B-{Sample.objects.count() + 1:02d}", "today": jdate.today_str(),
                                                        "blank_tests": range(max(0, 4 - len(cur.tests if cur else [])))})


# ---------------------------------------------------------------- ورود بار و کنترل کیفی
@login_required
def inbound_page(request, pk=None):
    cur = get_object_or_404(Inbound, pk=pk) if pk else None
    if request.method == "POST":
        act = request.POST.get("act", "save")
        if act == "decide" and cur:
            _run(request, lambda: ops.decide_inbound(request.user, cur, request.POST.get("decision"), request.POST.get("decision_note")), "تصمیم ثبت شد.")
            return redirect(f"/inbound/{cur.id}/")
        inb, err = _run(request, lambda: ops.save_inbound(request.user, request.POST, cur), "ذخیره شد.")
        if not err:
            return redirect(f"/inbound/{inb.id}/")
    qs = Inbound.objects.select_related("item", "supplier", "order")
    if request.GET.get("all") != "1":
        qs = qs.exclude(stage=5)
    steps = [(v, t, cur and (v < cur.stage or cur.stage == 5), cur and v == cur.stage and cur.stage != 5) for v, t in Inbound.Stage.choices]
    return render(request, "purchasing/inbound.html", {"rows": qs[:300], "cur": cur, "steps": steps, "suppliers": _suppliers(),
                                                        "orders": ops.visible_orders(request.user).exclude(stage__in=("received", "cancelled")),
                                                        "all": request.GET.get("all") == "1", "now": jdate.today_str() + " " + jdate.timezone.localtime().strftime("%H:%M"),
                                                        "blank_tests": range(max(0, 5 - len(cur.tests if cur else [])))})


# ---------------------------------------------------------------- خرابی و مرجوعی
@login_required
def defects_page(request, pk=None):
    cur = get_object_or_404(Defect, pk=pk) if pk else None
    if request.method == "POST":
        act = request.POST.get("act")
        if act == "new":
            d, err = _run(request, lambda: ops.save_defect(request.user, request.POST), "پرونده‌ی خرابی ثبت شد.")
            return redirect(f"/defects/{d.id}/" if d else "/defects/")
        if act == "action" and cur:
            _run(request, lambda: ops.defect_action(request.user, cur, request.POST.get("note"), request.POST.get("next_due")), "اقدام ثبت شد.")
        elif act == "close" and cur:
            _run(request, lambda: ops.close_defect(request.user, cur, request.POST.get("note")), "پرونده بسته شد.")
        elif act == "return":
            _run(request, lambda: ops.save_return(request.user, request.POST), "مرجوعی ثبت شد.")
        elif act in ("done", "cancelled"):
            r = get_object_or_404(StockReturn, pk=request.POST.get("rid"))
            _run(request, lambda: ops.set_return(request.user, r, act), "وضعیت مرجوعی ثبت شد.")
        return redirect(request.path)
    qs = Defect.objects.select_related("item", "supplier", "owner")
    if request.GET.get("all") != "1":
        qs = qs.exclude(status="closed")
    return render(request, "purchasing/defects.html", {"rows": qs[:300], "cur": cur, "returns": StockReturn.objects.select_related("item", "supplier")[:200],
                                                        "causes": Defect.Cause.choices, "buyers": s.buyers(), "suppliers": _suppliers(),
                                                        "all": request.GET.get("all") == "1", "today": jdate.today_str(),
                                                        "default_due": jdate.today_str() + " 10:00"})


# ---------------------------------------------------------------- برون‌سپاری
@login_required
def outsource_page(request, pk=None):
    cur = get_object_or_404(OutsourceJob, pk=pk) if pk else None
    if request.method == "POST":
        _, err = _run(request, lambda: ops.save_job(request.user, request.POST, cur), "کار برون‌سپاری ذخیره شد.")
        if not err:
            return redirect("/outsource/")
    rows = OutsourceJob.objects.select_related("contractor", "item_sent")[:300]
    return render(request, "purchasing/outsource.html", {"rows": rows, "cur": cur, "kinds": OutsourceJob.Kind.choices, "suppliers": _suppliers(),
                                                          "today": jdate.today_str()})


# ---------------------------------------------------------------- تأمین‌کنندگان
@login_required
def suppliers_page(request, pk=None):
    cur = get_object_or_404(Supplier, pk=pk) if pk else None
    if request.method == "POST":
        def save():
            sup = cur or Supplier()
            name = s.text(request.POST.get("name"), 200, "نام", True)
            if Supplier.objects.filter(name=name).exclude(pk=sup.pk).exists():
                raise s.Invalid("این نام قبلاً ثبت شده است.")
            sup.name, sup.group, sup.phone = name, s.text(request.POST.get("group"), 120), s.text(request.POST.get("phone"), 60)
            sup.save()
            return sup
        sup, err = _run(request, save, "تأمین‌کننده ذخیره شد.")
        if not err:
            return redirect(f"/suppliers/{sup.id}/")
    q = (request.GET.get("q") or "").strip()[:50]
    qs = Supplier.objects.annotate(n_inq=Count("inquiries", distinct=True), n_samples=Count("samples", distinct=True))
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(group__icontains=q))
    scores = {r["id"]: r for r in ops.supplier_scores(jdate.today() - dt.timedelta(days=365), jdate.today())}
    rows = list(qs.order_by("name")[:400])
    for r in rows:
        r.ev = scores.get(r.id)
    detail = None
    if cur:
        detail = {"inquiries": cur.inquiries.select_related("request__item").order_by("-inquiry_date")[:20],
                  "samples": cur.samples.all()[:20], "ev": scores.get(cur.id),
                  "purchases": PurchaseRecord.objects.filter(supplier_name=cur.name).select_related("item")[:20]}
    return render(request, "purchasing/suppliers.html", {"rows": rows, "cur": cur, "q": q, "detail": detail, "total": Supplier.objects.count()})


# ---------------------------------------------------------------- ارزیابی
@login_required
def evaluation_page(request):
    fr, to = _range(request, 90)
    if request.method == "POST" and s.is_manager(request.user):
        def rate():
            b = s.buyers().get(pk=int(request.POST.get("buyer")))
            y, m = ops.jmonth(jdate.today())
            BuyerRating.objects.update_or_create(buyer=b, year=y, month=m, defaults={
                "score": s.number(request.POST.get("score"), "نمره", integer=True, lo=1, hi=4), "note": s.text(request.POST.get("note"), 300)})

        def weights():
            st = Settings.get()
            w = [s.number(request.POST.get(k), "وزن", integer=True, lo=0, hi=100, allow_zero=True) for k in ("w_on_time", "w_quality", "w_damage", "w_price")]
            if sum(w) != 100:
                raise s.Invalid("جمع وزن‌ها باید ۱۰۰ باشد.")
            st.w_on_time, st.w_quality, st.w_damage, st.w_price = w
            st.damage_limit = s.number(request.POST.get("damage_limit"), "سقف خرابی")
            st.save()
        _run(request, rate if request.POST.get("act") == "rate" else weights, "ذخیره شد.")
        return redirect(request.get_full_path())
    return render(request, "purchasing/evaluation.html", {"sups": ops.supplier_scores(fr, to), "buys": ops.buyer_scores(fr, to), "st": Settings.get(),
                                                          "fr": jdate.fmt(fr), "to": jdate.fmt(to), "tab": request.GET.get("tab", "s")})


# ---------------------------------------------------------------- گزارش کار روزانه
@login_required
def work_report_page(request):
    try:
        day = jdate.parse(request.GET["date"]) if request.GET.get("date") else jdate.today()
    except ValueError:
        day = jdate.today()
    who = request.user
    if (request.GET.get("user") or "").isdigit() and s.is_manager(request.user):
        who = get_object_or_404(s.User, pk=int(request.GET["user"]))
    from .models import WorkReport
    wr = WorkReport.objects.filter(user=who, date=day).first()
    if request.method == "POST" and who == request.user:
        extra = list(wr.extra) if wr else []
        if request.POST.get("text"):
            extra.append({"at": s.text(request.POST.get("at"), 5), "text": s.text(request.POST.get("text"), 300)})
        if request.POST.get("remove", "").isdigit():
            i = int(request.POST["remove"])
            extra = [e for k, e in enumerate(extra) if k != i]
        _run(request, lambda: ops.submit_report(request.user, day, extra, request.POST.get("submit") == "1"),
             "گزارش ارسال شد." if request.POST.get("submit") == "1" else None)
        return redirect(f"/work-report/?date={jdate.fmt(day)}")
    entries = wr.snapshot if wr and wr.submitted_at else ops.day_entries(who, day)
    status = []
    if s.is_manager(request.user):
        sub = {w.user_id: w for w in WorkReport.objects.filter(date=day)}
        status = [(u, "submitted" if sub.get(u.id) and sub[u.id].submitted_at else ("draft" if u.id in sub else "none")) for u in s.buyers()]
    return render(request, "purchasing/work_report.html", {"who": who, "day": jdate.fmt(day), "wr": wr, "entries": entries, "status": status,
                                                            "mine": who == request.user, "buyers": s.buyers(),
                                                            "missed": Reminder.objects.filter(user=who, status="fired").count()})


# ---------------------------------------------------------------- یادآوری و هشدار
@login_required
def reminders_page(request, pk=None):
    cur = get_object_or_404(Reminder, pk=pk, user=request.user) if pk else None
    if request.method == "POST":
        act = request.POST.get("act", "save")
        if act == "save":
            _run(request, lambda: ops.save_reminder(request.user, request.POST, cur), "یادآوری ذخیره شد.")
        elif cur and act == "done":
            _run(request, lambda: ops.reminder_done(request.user, cur))
        elif cur and act == "snooze":
            _run(request, lambda: ops.reminder_snooze(request.user, cur, request.POST.get("minutes")))
        elif cur and act == "cancel":
            cur.status = "cancelled"
            cur.save(update_fields=["status"])
        back = request.POST.get("back") or ""
        return redirect(back if back.startswith(("/", "?")) and not back.startswith("//") else "/reminders/")
    import jdatetime
    t = jdatetime.date.today()
    try:
        y, m = int(request.GET.get("y") or t.year), int(request.GET.get("m") or t.month)
        if not 1 <= m <= 12:
            raise ValueError
    except ValueError:
        y, m = t.year, t.month
    first = jdatetime.date(y, m, 1)
    length = 31 if m <= 6 else 30 if m <= 11 else (30 if first.isleap() else 29)
    lead = (first.togregorian().weekday() + 2) % 7  # شنبه = ۰
    g0, g1 = first.togregorian(), jdatetime.date(y, m, length).togregorian()
    mine = Reminder.objects.filter(user=request.user, due_at__date__range=(g0, g1)).exclude(status="cancelled")
    by_day = {}
    for r in mine:
        by_day.setdefault(jdatetime.date.fromgregorian(date=jdate.timezone.localtime(r.due_at).date()).day, []).append(r)
    try:
        sel = int(request.GET.get("d") or (t.day if (y, m) == (t.year, t.month) else 1))
    except ValueError:
        sel = 1
    cells = [None] * lead + list(range(1, length + 1))
    cells += [None] * ((7 - len(cells) % 7) % 7)
    py, pm = ops.add_months(y, m, -1)
    ny, nm = ops.add_months(y, m, 1)
    return render(request, "purchasing/reminders.html", {
        "cells": [(d, len(by_day.get(d, [])), d == t.day and (y, m) == (t.year, t.month)) for d in cells], "sel": sel,
        "day_items": by_day.get(sel, []), "month": ops.month_label(y, m), "y": y, "m": m, "prev": (py, pm), "next": (ny, nm),
        "overdue": ops.open_reminders(request.user), "cur": cur, "repeats": Reminder.Repeat.choices,
        "default_due": f"{y}/{m:02d}/{min(sel, length):02d} 10:00", "days": ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"]})


# ---------------------------------------------------------------- گزارش‌ها
@login_required
def reports_page(request):
    fr, to = _range(request)
    g = request.GET
    buyer = int(g["buyer"]) if (g.get("buyer") or "").isdigit() else None
    supplier = int(g["supplier"]) if (g.get("supplier") or "").isdigit() else None
    if not s.is_manager(request.user):
        buyer = request.user.id
    d = ops.report_data(fr, to, buyer=buyer, supplier=supplier)
    from .charts import build
    return render(request, "purchasing/reports.html", {**d, **build(d), "fr": jdate.fmt(fr), "to": jdate.fmt(to), "g": g, "buyers": s.buyers(),
                                                       "supplier_opts": Supplier.objects.filter(Q(inquiries__isnull=False)).distinct().order_by("name")[:300]})
