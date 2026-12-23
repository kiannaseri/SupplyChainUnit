import tempfile
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import jdate
from . import services as s
from .excel_import import import_workbook
from .models import Inquiry, Item, Notification, PurchaseRecord, Request, Supplier

STATIC = Path(__file__).resolve().parent / "static" / "purchasing"


def manager_only(fn):
    def wrap(request, *a, **kw):
        if not s.is_manager(request.user):
            raise PermissionDenied
        return fn(request, *a, **kw)
    return login_required(wrap)


@login_required
def home(request):
    return redirect("dashboard")


@login_required
def request_list(request):
    qs = s.visible_requests(request.user)
    status = request.GET.get("status", "open")
    groups = {"open": ("new", "in_progress", "rejected"), "waiting": ("waiting", "temporary"), "done": ("approved",), "cancelled": ("cancelled",)}
    if status in groups:
        qs = qs.filter(status__in=groups[status])
    who = request.GET.get("assignee")
    if who and who.isdigit() and s.is_manager(request.user):
        qs = qs.filter(assignee_id=int(who))
    q = (request.GET.get("q") or "").strip()[:60]
    if q:
        qs = qs.filter(Q(item__name__icontains=q) | Q(item__code__icontains=jdate.latin(q)) | Q(number__iexact=jdate.latin(q) if jdate.latin(q).isdigit() else -1))
    counts = {k: s.visible_requests(request.user).filter(status__in=v).count() for k, v in groups.items()}
    return render(request, "purchasing/request_list.html", {"rows": qs[:500], "status": status, "counts": counts, "q": q,
                                                            "assignee": who or "", "buyers": s.buyers()})


def _request_form(request, r=None):
    data = request.POST if request.method == "POST" else None
    if data is not None:
        try:
            r = s.save_request(request.user, data, r)
            messages.success(request, f"درخواست {jdate.fa(r.number)} ثبت شد و در کارتابل {s.display_name(r.assignee)} نشست.")
            return redirect("request_detail", r.id)
        except s.Invalid as e:
            messages.error(request, str(e))
    init = data or ({"code": r.item.code, "name": r.item.name, "unit": r.unit, "need_date": jdate.fmt(r.need_date),
                     "quantity": jdate.fa(r.quantity.normalize()), "assignee": str(r.assignee_id), "priority": str(r.priority),
                     "description": r.description} if r else {"need_date": jdate.today_str(), "priority": "3"})
    if not r and data is None and request.GET.get("code"):
        it = Item.objects.filter(code=jdate.latin(request.GET["code"])).first()
        if it:
            init.update({"code": it.code, "name": it.name, "unit": it.unit, "quantity": jdate.latin(request.GET.get("qty") or ""),
                         "assignee": str(it.default_assignee_id or "")})
    return render(request, "purchasing/request_form.html", {"r": r, "f": init, "buyers": s.buyers(), "priorities": Request.Priority.choices})


@manager_only
def request_new(request):
    return _request_form(request)


@manager_only
def request_edit(request, pk):
    return _request_form(request, get_object_or_404(Request, pk=pk))


@login_required
def request_detail(request, pk):
    r = get_object_or_404(s.visible_requests(request.user), pk=pk)
    s.mark_seen(request.user, r)
    edit_id = request.GET.get("edit")
    editing = r.inquiries.filter(pk=edit_id, decision="").first() if edit_id and edit_id.isdigit() else None
    form = None
    if request.method == "POST":
        try:
            s.save_inquiry(request.user, r, request.POST, editing)
            messages.success(request, "استعلام ذخیره شد.")
            return redirect("request_detail", r.id)
        except s.Invalid as e:
            messages.error(request, str(e))
            form = request.POST
    if form is None and editing:
        form = {"inquiry_date": jdate.fmt(editing.inquiry_date), "supplier": editing.supplier.name, "unit_price": editing.unit_price,
                "payment_type": editing.payment_type, "payment_days": editing.payment_period if editing.payment_type == "daily" else "",
                "payment_months": editing.payment_period if editing.payment_type == "monthly" else "",
                "has_freight": "yes" if editing.has_freight else "no", "freight_per_kg": editing.freight_per_kg or "",
                "delivery_workdays": editing.delivery_workdays, "delivery_basis": editing.delivery_basis, "description": editing.description}
    form = form or {"inquiry_date": jdate.today_str()}
    can_inquire = r.is_open and (request.user.id == r.assignee_id or s.is_manager(request.user))
    return render(request, "purchasing/request_detail.html", {
        "r": r, "inquiries": r.inquiries.select_related("supplier", "decided_by"), "hist": s.history(r.item, exclude_request=r),
        "f": form, "editing": editing, "can_inquire": can_inquire, "is_assignee": request.user.id == r.assignee_id,
        "can_decide": s.is_manager(request.user) and r.status in ("waiting", "temporary"),
        "suppliers": Supplier.objects.values_list("name", flat=True)[:3000], "days": range(1, 30), "months": range(1, 5),
        "bases": Inquiry.Basis.choices, "today": jdate.today_str()})


def _act(request, fn, back):
    try:
        fn()
    except s.Invalid as e:
        messages.error(request, str(e))
    return redirect(back)


@require_POST
@login_required
def request_send(request, pk):
    r = get_object_or_404(s.visible_requests(request.user), pk=pk)

    def go():
        s.send_for_approval(request.user, r)
        messages.success(request, "برای تأیید مدیر فرستاده شد.")
    return _act(request, go, f"/requests/{r.id}/")


@require_POST
@manager_only
def request_cancel(request, pk):
    r = get_object_or_404(Request, pk=pk)
    return _act(request, lambda: s.cancel_request(request.user, r), f"/requests/{r.id}/")


@require_POST
@login_required
def inquiry_delete(request, pk):
    q = get_object_or_404(Inquiry.objects.filter(request__in=s.visible_requests(request.user)), pk=pk)
    return _act(request, lambda: s.delete_inquiry(request.user, q), f"/requests/{q.request_id}/")


@require_POST
@manager_only
def inquiry_decide(request, pk):
    q = get_object_or_404(Inquiry, pk=pk)

    def go():
        s.decide(request.user, q, request.POST)
        messages.success(request, "تصمیم ثبت شد و به کارشناس خبر داده شد.")
    return _act(request, go, f"/requests/{q.request_id}/")


@login_required
def item_lookup(request):
    info = s.item_info(request.GET.get("code") or "")
    return JsonResponse(info or {}, json_dumps_params={"ensure_ascii": False})


@login_required
def history_page(request):
    q = (request.GET.get("q") or "").strip()[:60]
    rows = PurchaseRecord.objects.select_related("item")
    inq = Inquiry.objects.select_related("supplier", "request__item")
    if q:
        lq = jdate.latin(q)
        rows = rows.filter(Q(item__code__icontains=lq) | Q(item__name__icontains=q) | Q(supplier_name__icontains=q))
        inq = inq.filter(Q(request__item__code__icontains=lq) | Q(request__item__name__icontains=q) | Q(supplier__name__icontains=q))
    return render(request, "purchasing/history.html", {"q": q, "rows": rows[:200], "inq": inq.order_by("-inquiry_date", "-id")[:200]})


@manager_only
def import_page(request):
    result = None
    if request.method == "POST" and request.FILES.get("file"):
        f = request.FILES["file"]
        if not f.name.lower().endswith((".xlsx", ".xlsm")):
            messages.error(request, "فقط فایل اکسل (xlsx) بفرستید.")
        else:
            with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as t:
                for chunk in f.chunks():
                    t.write(chunk)
            try:
                result = import_workbook(t.name)
                if "qc" in result:
                    q = result["qc"]
                    messages.success(request, f"گروه‌بندی کالا برای آزمون وارد شد: {jdate.fa(q['products'])} محصول با گروه و زیرگروه، "
                                              f"{jdate.fa(q['groups'])} گروه کنترل کیفیت؛ {jdate.fa(q['items'])} کالای برنامه هم گروه گرفت.")
                    if q["not_found"]:
                        messages.warning(request, f"{jdate.fa(len(q['not_found']))} محصول در فهرست کالاهای برنامه (کددار) نبود؛ در «نمونه و آزمون» قابل انتخاب‌اند ولی کد کالا ندارند: "
                                                  + "، ".join(q["not_found"][:12]) + ("…" if len(q["not_found"]) > 12 else ""))
                elif "samples" in result:
                    messages.success(request, f"بایگانی نمونه‌ها وارد شد: {jdate.fa(result['samples'])} نمونه با نتیجه‌ی آزمون.")
                else:
                    messages.success(request, f"وارد شد: {jdate.fa(result['items'])} کالا، {jdate.fa(result['suppliers'])} تأمین‌کننده، "
                                              f"{jdate.fa(result['purchases'])} سابقه‌ی خرید، {jdate.fa(result['bom'])} ردیف فرمول ساخت، "
                                              f"{jdate.fa(result['targets'])} تارگت، {jdate.fa(result['stock'])} موجودی.")
            except Exception:  # فایل خراب یا رمزدار
                messages.error(request, "این فایل خوانده نشد. اگر رمز دارد، رمز را بردارید و دوباره بفرستید.")
            finally:
                try:
                    Path(t.name).unlink(missing_ok=True)
                except OSError:  # ویندوز گاهی فایل را کمی دیرتر آزاد می‌کند؛ فایل موقت است و بعداً پاک می‌شود
                    pass
    return render(request, "purchasing/import.html", {"result": result})


@login_required
def notifications(request):
    rows = list(Notification.objects.filter(user=request.user)[:100])
    Notification.objects.filter(user=request.user, read_at__isnull=True).update(read_at=timezone.now())
    return render(request, "purchasing/notifications.html", {"rows": rows})


@login_required
def notifications_poll(request):
    from .ops import fire_due
    fire_due(request.user)
    after = request.GET.get("after") or "0"
    qs = Notification.objects.filter(user=request.user, read_at__isnull=True)
    new = qs.filter(id__gt=int(after) if after.isdigit() else 0).order_by("id")[:10]
    return JsonResponse({"unread": qs.count(), "items": [{"id": n.id, "text": n.text, "link": n.link} for n in new]},
                        json_dumps_params={"ensure_ascii": False})


@login_required
def notification_open(request, pk):
    n = get_object_or_404(Notification, pk=pk, user=request.user)
    n.read_at = n.read_at or timezone.now()
    n.save(update_fields=["read_at"])
    return redirect(n.link or "/")


def service_worker(request):
    return FileResponse(open(STATIC / "sw.js", "rb"), content_type="application/javascript")


def manifest(request):
    p = STATIC / "manifest.webmanifest"
    if not p.exists():
        raise Http404
    return FileResponse(open(p, "rb"), content_type="application/manifest+json")


def offline(request):
    return render(request, "purchasing/offline.html")
