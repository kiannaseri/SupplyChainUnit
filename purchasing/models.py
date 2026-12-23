"""Stage 1 of a purchase: the manager announces a need and assigns it to a buyer; the buyer records price inquiries;
the manager approves, rejects or temporarily approves an inquiry. Approved inquiries become purchase history."""
import uuid

from django.conf import settings
from django.db import models

USER = settings.AUTH_USER_MODEL


def display_name(u):
    return (u.get_full_name() or u.username) if u else ""


class TestProfile(models.Model):
    """مجموعه‌ی آزمون‌های یک گروه کالا (برگرفته از شیت‌های بایگانی نمونه‌ها)."""
    class Kind(models.TextChoices):
        RAW = "raw", "مواد اولیه"
        PACKAGING = "packaging", "ملزومات"
        PRODUCT = "product", "محصول"

    key = models.CharField(max_length=60, unique=True)
    title = models.CharField("عنوان", max_length=120)
    kind = models.CharField("نوع", max_length=12, choices=Kind.choices)
    keywords = models.JSONField(default=list, blank=True)
    sections = models.JSONField(default=list, blank=True)
    source = models.CharField(max_length=200, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["kind", "title"]

    def __str__(self):
        return self.title

    @property
    def field_count(self):
        return sum(len(s.get("fields", [])) for s in self.sections)


class QcGroup(models.Model):
    """گروه کالایی کنترل کیفیت (فایل «گروه بندی کالا برای آزمون»): بررسی‌های قبل از خرید و آزمون‌های بعد از ورود بار."""
    key = models.CharField(max_length=40, unique=True)
    title = models.CharField("گروه کالایی", max_length=120, unique=True)
    main = models.CharField("گروه اصلی", max_length=80, blank=True)
    kind = models.CharField(max_length=12, default="raw")
    pre_checks = models.JSONField(default=list, blank=True)   # [{title, desc, type}]
    post_tests = models.JSONField(default=list, blank=True)   # [{title, desc, type, unit}]
    keywords = models.JSONField(default=list, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["key"]

    def __str__(self):
        return self.title


class QcProduct(models.Model):
    """یک ردیف از «لیست کالاها»: همه‌ی محصولات و مواد اولیه و بسته‌بندی، با گروه و زیرگروه."""
    name = models.CharField("نام کالا", max_length=200, unique=True)
    main = models.CharField("گروه اصلی", max_length=80, db_index=True)
    sub = models.CharField("زیرگروه", max_length=120, db_index=True)
    family = models.CharField("خانواده محصول", max_length=120, blank=True)
    group_code = models.CharField("کد گروه", max_length=10, blank=True)
    qc_group = models.ForeignKey(QcGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name="products")
    item = models.ForeignKey("Item", on_delete=models.SET_NULL, null=True, blank=True, related_name="qc_products")

    class Meta:
        ordering = ["group_code", "name"]

    def __str__(self):
        return self.name


class Item(models.Model):
    class Kind(models.TextChoices):
        RAW = "raw", "مواد اولیه"
        PACKAGING = "packaging", "ملزومات"
        PRODUCT = "product", "محصول"
        OTHER = "other", "سایر"

    code = models.CharField("کد کالا", max_length=30, unique=True)
    name = models.CharField("نام کالا", max_length=200)
    unit = models.CharField("واحد سنجش", max_length=30, blank=True)
    kind = models.CharField("نوع کالا", max_length=12, choices=Kind.choices, blank=True, default="")
    test_profile = models.ForeignKey(TestProfile, verbose_name="آزمون‌ها", on_delete=models.SET_NULL, null=True, blank=True, related_name="items")
    qc_group = models.ForeignKey(QcGroup, verbose_name="گروه کنترل کیفیت", on_delete=models.SET_NULL, null=True, blank=True, related_name="items")
    group_code = models.CharField("کد گروه", max_length=10, blank=True)
    group_main = models.CharField("گروه اصلی", max_length=80, blank=True)
    group_sub = models.CharField("زیرگروه", max_length=120, blank=True)
    default_assignee = models.ForeignKey(USER, verbose_name="مسئول پیگیری پیش‌فرض", on_delete=models.SET_NULL, null=True,
                                         blank=True, related_name="+")

    class Meta:
        ordering = ["code"]
        verbose_name, verbose_name_plural = "کالا", "کالاها"

    def __str__(self):
        return f"{self.code} - {self.name}"


class Supplier(models.Model):
    name = models.CharField("نام تأمین‌کننده", max_length=200, unique=True)
    group = models.CharField("گروه کالایی", max_length=120, blank=True)
    phone = models.CharField("تلفن", max_length=60, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name, verbose_name_plural = "تأمین‌کننده", "تأمین‌کنندگان"

    def __str__(self):
        return self.name


class Request(models.Model):
    class Priority(models.IntegerChoices):
        URGENT = 1, "فوری"
        HIGH = 2, "بالا"
        NORMAL = 3, "عادی"

    class Status(models.TextChoices):
        NEW = "new", "جدید (دیده نشده)"
        IN_PROGRESS = "in_progress", "در دست کارشناس"
        WAITING = "waiting", "منتظر تأیید مدیر"
        APPROVED = "approved", "تأیید شد"
        TEMPORARY = "temporary", "تأیید موقت"
        REJECTED = "rejected", "عدم تأیید — استعلام جدید"
        CANCELLED = "cancelled", "لغو شد"

    number = models.PositiveIntegerField("شماره", unique=True)
    item = models.ForeignKey(Item, verbose_name="کالا", on_delete=models.PROTECT, related_name="requests")
    need_date = models.DateField("تاریخ اعلام نیاز")
    quantity = models.DecimalField("میزان نیاز", max_digits=16, decimal_places=3)
    unit = models.CharField("واحد سنجش", max_length=30)
    assignee = models.ForeignKey(USER, verbose_name="مسئول پیگیری", on_delete=models.PROTECT, related_name="assigned_requests")
    priority = models.PositiveSmallIntegerField("اولویت", choices=Priority.choices, default=Priority.NORMAL)
    description = models.TextField("توضیحات", blank=True)
    status = models.CharField("وضعیت", max_length=12, choices=Status.choices, default=Status.NEW)
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    seen_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["priority", "need_date", "-id"]
        verbose_name, verbose_name_plural = "درخواست خرید", "درخواست‌های خرید"

    def __str__(self):
        return f"درخواست {self.number}: {self.item.name}"

    @property
    def is_open(self):
        return self.status in (self.Status.NEW, self.Status.IN_PROGRESS, self.Status.REJECTED)


class Inquiry(models.Model):
    class Payment(models.TextChoices):
        CASH = "cash", "نقد"
        DAILY = "daily", "روزانه"
        MONTHLY = "monthly", "ماهانه"

    class Basis(models.TextChoices):
        PROFORMA = "proforma", "از زمان پرداخت پیش‌فاکتور"
        CHEQUE = "cheque", "پرداخت چک (وجه پرداخت پیش‌فاکتور)"
        SAMPLE = "sample", "اعلام طرح یا تأیید نمونه"

    class Decision(models.TextChoices):
        NONE = "", "منتظر تصمیم"
        APPROVED = "approved", "تأیید"
        REJECTED = "rejected", "عدم تأیید"
        TEMPORARY = "temporary", "موقت"

    request = models.ForeignKey(Request, on_delete=models.CASCADE, related_name="inquiries")
    inquiry_date = models.DateField("تاریخ استعلام")
    supplier = models.ForeignKey(Supplier, verbose_name="تأمین‌کننده", on_delete=models.PROTECT, related_name="inquiries")
    unit_price = models.BigIntegerField("قیمت واحد (ریال)")
    payment_type = models.CharField("نوع پرداخت", max_length=8, choices=Payment.choices)
    payment_period = models.PositiveSmallIntegerField("مدت پرداخت", null=True, blank=True)  # روز (۱–۲۹) یا ماه (۱–۴)
    has_freight = models.BooleanField("کرایه‌ی ارسال بار دارد", default=False)
    freight_per_kg = models.BigIntegerField("کرایه‌ی تخمینی هر کیلو (ریال)", null=True, blank=True)
    delivery_workdays = models.PositiveSmallIntegerField("زمان تحویل (روز کاری تا درب کارخانه)")
    delivery_basis = models.CharField("مبدأ شمارش زمان تحویل", max_length=10, choices=Basis.choices)
    description = models.TextField("توضیحات کارشناس")
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    decision = models.CharField("تصمیم مدیر", max_length=10, choices=Decision.choices, blank=True, default="")
    decision_date = models.DateField("تاریخ تأیید مدیریت", null=True, blank=True)
    decision_note = models.CharField("یادداشت مدیر", max_length=500, blank=True)
    decided_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["unit_price", "id"]
        verbose_name, verbose_name_plural = "استعلام", "استعلام‌ها"

    @property
    def payment_title(self):
        if self.payment_type == self.Payment.CASH:
            return "نقد"
        unit = "روزه" if self.payment_type == self.Payment.DAILY else "ماهه"
        return f"{self.payment_period} {unit}"

    @property
    def landed_price(self):
        """قیمت واحد به‌اضافه‌ی کرایه‌ی تخمینی هر کیلو (وقتی واحد کیلوگرم است)."""
        unit = (self.request.unit or "").replace(" ", "")
        if self.has_freight and self.freight_per_kg and unit in ("کیلو", "کیلوگرم", "kg", "كيلوگرم"):
            return self.unit_price + self.freight_per_kg
        return None


class PurchaseRecord(models.Model):
    """سابقه‌ی خرید: از استعلام تأییدشده یا از اکسل «مشخصات خرید»."""

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="purchases")
    date = models.DateField("تاریخ")
    supplier_name = models.CharField("تأمین‌کننده", max_length=200)
    unit_price = models.BigIntegerField("قیمت واحد (ریال)", null=True, blank=True)
    quantity = models.DecimalField("مقدار", max_digits=16, decimal_places=3, null=True, blank=True)
    freight_per_unit = models.BigIntegerField("کرایه‌ی هر واحد (ریال)", null=True, blank=True)
    payment = models.CharField("شرایط پرداخت", max_length=60, blank=True)
    inquiry = models.OneToOneField(Inquiry, on_delete=models.SET_NULL, null=True, blank=True, related_name="purchase")
    source = models.CharField(max_length=10, default="inquiry")  # inquiry | excel

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name, verbose_name_plural = "سابقه‌ی خرید", "سوابق خرید"


class Notification(models.Model):
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="scu_notifications")
    text = models.CharField(max_length=300)
    link = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]


# ================================================================ مرحله‌های بعد از تأیید (طبق طرح؛ با توضیح مرحله‌ی ۲ اصلاح می‌شود)
class Settings(models.Model):
    w_on_time = models.PositiveSmallIntegerField("وزن تحویل به‌موقع", default=30)
    w_quality = models.PositiveSmallIntegerField("وزن کیفیت (نمونه و آزمون)", default=30)
    w_damage = models.PositiveSmallIntegerField("وزن خرابی بار", default=20)
    w_price = models.PositiveSmallIntegerField("وزن قیمت", default=20)
    damage_limit = models.DecimalField("سقف مجاز خرابی بار (٪)", max_digits=5, decimal_places=2, default=2)

    @classmethod
    def get(cls):
        return cls.objects.get_or_create(pk=1)[0]


class ItemPlan(models.Model):
    """پارامترهای برنامه‌ریزی هر کالا (MRP و نقطه‌ی سفارش)."""

    item = models.OneToOneField(Item, on_delete=models.CASCADE, related_name="plan")
    stock = models.DecimalField("موجودی", max_digits=16, decimal_places=3, default=0)
    stock_date = models.DateField("تاریخ موجودی", null=True, blank=True)
    avg_monthly_use = models.DecimalField("میانگین مصرف ماهانه", max_digits=16, decimal_places=3, default=0)
    max_monthly_use = models.DecimalField("حداکثر مصرف ماهانه", max_digits=16, decimal_places=3, default=0)
    lead_time_days = models.PositiveSmallIntegerField("لیدتایم (روز)", default=7)
    min_order_qty = models.DecimalField("حداقل سفارش", max_digits=16, decimal_places=3, default=0)
    pack_size = models.DecimalField("مقدار هر بسته", max_digits=16, decimal_places=3, default=0)
    pack_title = models.CharField("نام بسته", max_length=20, blank=True)
    safety_stock = models.DecimalField("ذخیره‌ی اطمینان دستی", max_digits=16, decimal_places=3, null=True, blank=True)


class BomLine(models.Model):
    product = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="bom_lines")
    component = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="used_in")
    qty_per_unit = models.DecimalField("ضریب مصرف", max_digits=16, decimal_places=6)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["product", "component"], name="bom_unique")]


class Target(models.Model):
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="targets")
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    quantity = models.DecimalField(max_digits=16, decimal_places=3)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "year", "month"], name="target_unique")]


class PurchaseOrder(models.Model):
    class Stage(models.TextChoices):
        ORDERED = "ordered", "سفارش داده شد"
        PROFORMA = "proforma", "پیش‌فاکتور"
        PREPAID = "prepaid", "پیش‌پرداخت"
        PRODUCTION = "production", "در تولید / چاپ"
        SHIPPED = "shipped", "ارسال شد"
        PARTIAL = "partial", "رسید جزئی"
        RECEIVED = "received", "رسید کامل"
        CANCELLED = "cancelled", "لغو شد"

    number = models.PositiveIntegerField("شماره سفارش", unique=True)
    request = models.OneToOneField(Request, on_delete=models.PROTECT, related_name="order")
    inquiry = models.OneToOneField(Inquiry, on_delete=models.PROTECT, related_name="order")
    order_date = models.DateField("تاریخ سفارش")
    basis_date = models.DateField("تاریخ شروع شمارش تحویل", null=True, blank=True)
    expected_date = models.DateField("موعد تحویل", null=True, blank=True)
    received_qty = models.DecimalField("مقدار رسیده", max_digits=16, decimal_places=3, default=0)
    stage = models.CharField("مرحله", max_length=12, choices=Stage.choices, default=Stage.ORDERED)
    received_date = models.DateField("تاریخ رسید کامل", null=True, blank=True)

    class Meta:
        ordering = ["-id"]

    @property
    def is_open(self):
        return self.stage not in (self.Stage.RECEIVED, self.Stage.CANCELLED)


class FollowUp(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="followups")
    stage = models.CharField(max_length=12, blank=True)
    note = models.CharField(max_length=500, blank=True)
    received_qty = models.DecimalField(max_digits=16, decimal_places=3, null=True, blank=True)
    next_due = models.DateTimeField(null=True, blank=True)
    user = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class Reminder(models.Model):
    class Repeat(models.TextChoices):
        NONE = "", "یک‌بار"
        DAILY = "daily", "هر روز"
        WEEKLY = "weekly", "هر هفته"
        MONTHLY = "monthly", "هر ماه"

    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="reminders")
    title = models.CharField(max_length=200)
    due_at = models.DateTimeField()
    repeat = models.CharField(max_length=8, choices=Repeat.choices, blank=True, default="")
    link = models.CharField(max_length=120, blank=True)
    kind = models.CharField(max_length=12, blank=True, default="manual")
    object_id = models.PositiveBigIntegerField(null=True, blank=True)
    status = models.CharField(max_length=10, default="pending")  # pending | fired | done | cancelled
    fired_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_at", "id"]


class Sample(models.Model):
    class Result(models.TextChoices):
        PENDING = "", "منتظر آزمون"
        APPROVED = "approved", "تأیید"
        CONDITIONAL = "conditional", "مشروط / ارفاقی"
        TEMPORARY = "temporary", "موقت"
        REJECTED = "rejected", "رد"

    code = models.CharField("کد نمونه", max_length=60, unique=True)
    received_date = models.DateField("تاریخ دریافت", null=True, blank=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="samples", null=True, blank=True)
    profile = models.ForeignKey(TestProfile, verbose_name="آزمون‌ها", on_delete=models.SET_NULL, null=True, blank=True, related_name="samples")
    answers = models.JSONField("نتایج آزمون", default=dict, blank=True)
    qc_group = models.ForeignKey(QcGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name="samples")
    pre_checks = models.JSONField("بررسی‌های قبل از خرید", default=dict, blank=True)  # {title: {status, note}}
    qc_product = models.ForeignKey(QcProduct, verbose_name="محصول", on_delete=models.SET_NULL, null=True, blank=True, related_name="samples")
    qc_results = models.JSONField("نتایج آزمون‌های کنترل کیفیت روی نمونه", default=dict, blank=True)
    imported = models.BooleanField(default=False)
    item = models.ForeignKey(Item, on_delete=models.SET_NULL, null=True, blank=True, related_name="samples")
    title = models.CharField("نام نمونه", max_length=200)
    category = models.CharField("گروه کالایی", max_length=80, blank=True)
    brand = models.CharField("برند", max_length=80, blank=True)
    color = models.CharField("رنگ", max_length=120, blank=True)
    taste = models.CharField("طعم", max_length=120, blank=True)
    aroma = models.CharField("عطر", max_length=120, blank=True)
    tests = models.JSONField("آزمون‌ها", default=list, blank=True)
    result = models.CharField("نتیجه", max_length=12, choices=Result.choices, blank=True, default="")
    result_date = models.DateField(null=True, blank=True)
    note = models.CharField("توضیحات", max_length=500, blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-received_date", "-id"]


class Inbound(models.Model):
    class Stage(models.IntegerChoices):
        ANNOUNCED = 1, "اعلام بار در راه"
        MATCHED = 2, "انطباق محموله"
        VISUAL = 3, "بررسی ظاهری انبار"
        LAB = 4, "آزمون آزمایشگاه"
        DECIDED = 5, "تأیید نهایی"

    class Decision(models.TextChoices):
        NONE = "", "—"
        ACCEPTED = "accepted", "تأیید و رسید انبار"
        CONCESSION = "concession", "مجوز ارفاقی"
        RETURNED = "returned", "مرجوعی به تأمین‌کننده"

    number = models.PositiveIntegerField(unique=True)
    order = models.ForeignKey(PurchaseOrder, on_delete=models.SET_NULL, null=True, blank=True, related_name="inbounds")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="inbounds")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="inbounds")
    expected_date = models.DateField(null=True, blank=True)
    arrived_at = models.DateTimeField(null=True, blank=True)
    ordered_qty = models.DecimalField(max_digits=16, decimal_places=3, default=0)
    gross_qty = models.DecimalField(max_digits=16, decimal_places=3, null=True, blank=True)
    net_qty = models.DecimalField(max_digits=16, decimal_places=3, null=True, blank=True)
    damaged_qty = models.DecimalField(max_digits=16, decimal_places=3, default=0)
    scale = models.BooleanField("باسکول", default=False)
    package_type = models.CharField(max_length=60, blank=True)
    package_count = models.PositiveIntegerField(null=True, blank=True)
    batch_no = models.CharField(max_length=60, blank=True)
    production_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    visual_ok = models.BooleanField(null=True)
    visual_note = models.CharField(max_length=300, blank=True)
    tests = models.JSONField(default=list, blank=True)  # [{name, result, standard, ok}] (قدیمی)
    profile = models.ForeignKey(TestProfile, verbose_name="آزمون‌ها", on_delete=models.SET_NULL, null=True, blank=True, related_name="inbounds")
    answers = models.JSONField("نتایج آزمون", default=dict, blank=True)
    qc_group = models.ForeignKey(QcGroup, verbose_name="گروه کنترل کیفیت", on_delete=models.SET_NULL, null=True, blank=True, related_name="inbounds")
    qc_results = models.JSONField("نتایج آزمون بعد از ورود", default=dict, blank=True)  # {title: {value, unit, limit, status, note}}
    lab_result = models.CharField("نتیجه نهایی محموله", max_length=12, blank=True,
                                  choices=[("pass", "قبول"), ("conditional", "مشروط"), ("fail", "مردود")])
    lab_inspector = models.CharField("بازرس کنترل کیفیت", max_length=80, blank=True)
    lab_date = models.DateField("تاریخ آزمون", null=True, blank=True)
    lab_note = models.CharField("توضیحات و اقدام اصلاحی", max_length=500, blank=True)
    stage = models.PositiveSmallIntegerField(choices=Stage.choices, default=Stage.ANNOUNCED)
    decision = models.CharField(max_length=12, choices=Decision.choices, blank=True, default="")
    decision_note = models.CharField(max_length=300, blank=True)
    decided_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    @property
    def damage_pct(self):
        base = self.net_qty or self.ordered_qty
        return round(float(self.damaged_qty) * 100 / float(base), 2) if base else 0


class Defect(models.Model):
    class Cause(models.TextChoices):
        TORN = "torn", "پارگی بسته"
        SIZE = "size", "ابعاد / مشخصات نادرست"
        MOISTURE = "moisture", "رطوبت بالا"
        PRINT = "print", "چسب و چاپ"
        CONTAMINATION = "contamination", "آلودگی"
        SHORTAGE = "shortage", "کسری وزن / تعداد"
        QUALITY = "quality", "کیفیت (آزمون مردود)"
        OTHER = "other", "سایر"

    class Status(models.TextChoices):
        OPEN = "open", "باز"
        FOLLOWING = "following", "در پیگیری"
        RETURNED = "returned", "مرجوع شد"
        CLOSED = "closed", "بسته شد"

    number = models.PositiveIntegerField(unique=True)
    date = models.DateField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="defects")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, null=True, blank=True, related_name="defects")
    inbound = models.ForeignKey(Inbound, on_delete=models.SET_NULL, null=True, blank=True, related_name="defects")
    reporter = models.CharField(max_length=80, blank=True)
    cause = models.CharField(max_length=14, choices=Cause.choices, default=Cause.OTHER)
    problem = models.CharField(max_length=500)
    total_qty = models.DecimalField(max_digits=16, decimal_places=3, default=0)
    damaged_qty = models.DecimalField(max_digits=16, decimal_places=3, default=0)
    loss_amount = models.BigIntegerField(default=0)
    owner = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    @property
    def pct(self):
        return round(float(self.damaged_qty) * 100 / float(self.total_qty), 2) if self.total_qty else None


class DefectAction(models.Model):
    defect = models.ForeignKey(Defect, on_delete=models.CASCADE, related_name="actions")
    note = models.CharField(max_length=500)
    next_due = models.DateTimeField(null=True, blank=True)
    user = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class StockReturn(models.Model):
    class Kind(models.TextChoices):
        TO_SUPPLIER = "to_supplier", "برگشت به تأمین‌کننده"
        FROM_PRODUCTION = "from_production", "برگشت از تولید به انبار"

    number = models.PositiveIntegerField(unique=True)
    date = models.DateField()
    kind = models.CharField(max_length=16, choices=Kind.choices)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=16, decimal_places=3)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    defect = models.ForeignKey(Defect, on_delete=models.SET_NULL, null=True, blank=True, related_name="returns")
    reason = models.CharField(max_length=300)
    status = models.CharField(max_length=10, default="pending")  # pending | done | cancelled
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-id"]


class OutsourceJob(models.Model):
    class Kind(models.TextChoices):
        MILL = "mill", "آسیاب"
        DRY = "dry", "خشک کردن"
        CANNING = "canning", "کنسرو / بسته‌بندی پیمانکار"
        OTHER = "other", "سایر"

    number = models.PositiveIntegerField(unique=True)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    contractor = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="jobs")
    item_sent = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    qty_sent = models.DecimalField(max_digits=16, decimal_places=3)
    sent_date = models.DateField()
    qty_received = models.DecimalField(max_digits=16, decimal_places=3, null=True, blank=True)
    received_date = models.DateField(null=True, blank=True)
    cost_total = models.BigIntegerField("هزینه‌ی کل (ریال)", default=0)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-id"]

    @property
    def loss_pct(self):
        if self.qty_received is None or not self.qty_sent:
            return None
        return round(float(self.qty_sent - self.qty_received) * 100 / float(self.qty_sent), 2)

    @property
    def cost_per_kg(self):
        q = self.qty_received or None
        return int(self.cost_total / q) if q else None


class WorkReport(models.Model):
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    date = models.DateField()
    extra = models.JSONField(default=list, blank=True)
    snapshot = models.JSONField(default=list, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "date"], name="wr_unique")]


class BuyerRating(models.Model):
    buyer = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    score = models.PositiveSmallIntegerField()
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["buyer", "year", "month"], name="rating_unique")]


def _photo_path(obj, filename):
    folder = f"defects/{obj.defect_id}" if obj.defect_id else f"returns/{obj.stock_return_id}"
    return f"{folder}/{uuid.uuid4().hex}.jpg"


class Photo(models.Model):
    """عکس پرونده‌ی خرابی یا مرجوعی (از دوربین یا گالری). روی سرور دوباره ذخیره می‌شود تا اطلاعات مکان و EXIF پاک شود."""
    defect = models.ForeignKey(Defect, on_delete=models.CASCADE, null=True, blank=True, related_name="photos")
    stock_return = models.ForeignKey("StockReturn", on_delete=models.CASCADE, null=True, blank=True, related_name="photos")
    image = models.FileField(upload_to=_photo_path)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    uploaded_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
