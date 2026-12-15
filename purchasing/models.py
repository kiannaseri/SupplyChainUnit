"""Stage 1 of a purchase: the manager announces a need and assigns it to a buyer; the buyer records price inquiries;
the manager approves, rejects or temporarily approves an inquiry. Approved inquiries become purchase history."""
from django.conf import settings
from django.db import models

USER = settings.AUTH_USER_MODEL


def display_name(u):
    return (u.get_full_name() or u.username) if u else ""


class Item(models.Model):
    code = models.CharField("کد کالا", max_length=30, unique=True)
    name = models.CharField("نام کالا", max_length=200)
    unit = models.CharField("واحد سنجش", max_length=30, blank=True)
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
