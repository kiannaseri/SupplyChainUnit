from . import jdate
from .services import is_manager

MENU = [
    ("/dashboard/", "داشبورد", False), ("/mrp/", "برنامه‌ریزی نیاز (MRP)", False), ("/requests/", "درخواست‌های خرید", False),
    ("/inquiries/", "استعلام قیمت", False), ("/orders/", "سفارش خرید و پیگیری", False), ("/samples/", "نمونه و آزمون", False),
    ("/inbound/", "ورود بار و کنترل کیفی", False), ("/defects/", "خرابی و مرجوعی", False), ("/outsource/", "برون‌سپاری (آسیاب، پیمانکار)", False),
    ("/suppliers/", "تأمین‌کنندگان", False), ("/evaluation/", "ارزیابی عملکرد", False), ("/work-report/", "گزارش کار روزانه", False),
    ("/reminders/", "یادآوری و هشدار", False), ("/reports/", "گزارش‌ها", False),
]
TOOLS = [("/requests/new/", "درخواست خرید جدید", True), ("/history/", "سوابق خرید و استعلام", False), ("/samples/groups/", "گروه‌های کالا و آزمون‌ها", False), ("/mrp/plan/", "پارامترهای کالا", True),
         ("/import/", "ورود از اکسل", True)]


def common(request):
    u = request.user
    mgr = is_manager(u) if u.is_authenticated else False
    path = request.path

    def build(items):
        out = []
        for href, label, only_mgr in items:
            if only_mgr and not mgr:
                continue
            on = path == href or (href not in ("/requests/", "/mrp/") and path.startswith(href)) or \
                (href == "/requests/" and path.startswith("/requests/") and path != "/requests/new/") or (href == "/mrp/" and path == "/mrp/")
            out.append({"href": href, "label": label, "on": on})
        return out
    return {"is_manager": mgr, "today": jdate.today_str(), "menu": build(MENU) if u.is_authenticated else [],
            "tools": build(TOOLS) if u.is_authenticated else []}
