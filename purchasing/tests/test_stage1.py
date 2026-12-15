import tempfile

import openpyxl
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from purchasing import jdate
from purchasing.excel_import import import_workbook
from purchasing.models import Inquiry, Item, Notification, PurchaseRecord, Request

U = get_user_model()
T = jdate.today_str()


def inquiry(**kw):
    d = {"inquiry_date": T, "supplier": "تأمین الف", "unit_price": "۱۲۰٬۰۰۰", "payment_type": "monthly", "payment_months": "2",
         "has_freight": "yes", "freight_per_kg": "5000", "delivery_workdays": "7", "delivery_basis": "proforma", "description": "قیمت تا آخر هفته معتبر"}
    d.update(kw)
    return d


class Stage1(TestCase):
    def setUp(self):
        call_command("setup_users", stdout=open("/dev/null", "w"))
        for u in U.objects.all():
            u.set_password("pw123456")
            u.save()
        self.mgr, self.akh, self.ali = (self.client_class() for _ in range(3))
        self.mgr.login(username="tadayon", password="pw123456")
        self.akh.login(username="akhavan", password="pw123456")
        self.ali.login(username="alipour", password="pw123456")
        self.akhavan = U.objects.get(username="akhavan")

    def new_request(self, **kw):
        d = {"code": "1001008001", "name": "شکر", "need_date": T, "quantity": "۸۴۰۰", "unit": "کیلوگرم",
             "assignee": str(self.akhavan.id), "priority": "1", "description": "برای تولید دی"}
        d.update(kw)
        return self.mgr.post("/requests/new/", d)

    def test_accounts(self):
        self.assertEqual(set(U.objects.values_list("username", flat=True)), {"tadayon", "pourhasan", "akhavan", "alipour"})
        self.assertTrue(U.objects.get(username="tadayon").is_superuser)
        r = self.client.post("/login/", {"username": "akhavan", "password": "pw123456"})
        self.assertEqual(r.status_code, 302)

    def test_full_stage_one(self):
        # manager: only managers can create; all eight fields; goes to the chosen buyer's panel with a notification
        self.assertEqual(self.akh.get("/requests/new/").status_code, 403)
        r = self.new_request()
        req = Request.objects.get()
        self.assertRedirects(r, f"/requests/{req.id}/")
        self.assertEqual((req.item.code, req.unit, str(req.quantity), req.priority, req.status), ("1001008001", "کیلوگرم", "8400.000", 1, "new"))
        self.assertEqual(Notification.objects.filter(user=self.akhavan).count(), 1)
        self.assertContains(self.akh.get("/requests/"), "شکر")
        self.assertNotContains(self.ali.get("/requests/"), "شکر")          # not alipour's
        self.assertEqual(self.ali.get(f"/requests/{req.id}/").status_code, 404)
        self.assertEqual(self.akh.get("/notifications/poll/").json()["unread"], 1)

        # buyer opens it: seen; adds inquiries; validation of every rule
        self.akh.get(f"/requests/{req.id}/")
        req.refresh_from_db()
        self.assertEqual(req.status, "in_progress")
        bad = [({"payment_type": "daily", "payment_days": "30"}, "بین"), ({"payment_type": "monthly", "payment_months": "5"}, "بین"),
               ({"payment_type": ""}, "شرایط پرداخت"), ({"has_freight": "yes", "freight_per_kg": ""}, "کرایه"),
               ({"has_freight": ""}, "کرایه"), ({"delivery_basis": "x"}, "زمان تحویل"), ({"delivery_workdays": "0"}, "زمان تحویل"),
               ({"description": "  "}, "توضیحات کارشناس"), ({"inquiry_date": "1405/13/40"}, "تاریخ"), ({"unit_price": "abc"}, "قیمت")]
        for over, word in bad:
            r = self.akh.post(f"/requests/{req.id}/", inquiry(**over))
            self.assertContains(r, word, msg_prefix=str(over))
        self.assertEqual(Inquiry.objects.count(), 0)
        self.akh.post(f"/requests/{req.id}/", inquiry())
        self.akh.post(f"/requests/{req.id}/", inquiry(supplier="تأمین ب", unit_price="118000", payment_type="daily", payment_days="15",
                                                     has_freight="no", freight_per_kg="", delivery_basis="sample", delivery_workdays="10"))
        self.akh.post(f"/requests/{req.id}/", inquiry(supplier="تأمین ج", payment_type="cash", delivery_basis="cheque"))
        a, b, c = Inquiry.objects.order_by("id")
        self.assertEqual((a.payment_title, b.payment_title, c.payment_title), ("2 ماهه", "15 روزه", "نقد"))
        self.assertEqual((a.freight_per_kg, b.freight_per_kg, a.landed_price), (5000, None, 125000))
        self.assertEqual(self.ali.post(f"/requests/{req.id}/", inquiry()).status_code, 404)

        # send to manager; no more inquiries while waiting
        self.akh.post(f"/requests/{req.id}/send/")
        req.refresh_from_db()
        self.assertEqual(req.status, "waiting")
        self.assertTrue(Notification.objects.filter(user__username="tadayon").exists())
        self.assertContains(self.akh.post(f"/requests/{req.id}/", inquiry(), follow=True), "دیگر استعلام ثبت نمی‌شود")

        # manager: reject needs a note; temporary needs the management approval date; approve closes the rest
        self.assertEqual(self.akh.post(f"/inquiries/{a.id}/decide/", {"decision": "approved", "decision_date": T}).status_code, 403)
        r = self.mgr.post(f"/inquiries/{c.id}/decide/", {"decision": "rejected", "decision_date": T}, follow=True)
        self.assertContains(r, "دلیل")
        self.mgr.post(f"/inquiries/{c.id}/decide/", {"decision": "rejected", "decision_date": T, "decision_note": "گران"})
        self.assertContains(self.mgr.post(f"/inquiries/{b.id}/decide/", {"decision": "temporary", "decision_date": ""}, follow=True), "تاریخ تأیید مدیریت")
        self.mgr.post(f"/inquiries/{b.id}/decide/", {"decision": "temporary", "decision_date": "1405/10/01"})
        req.refresh_from_db()
        self.assertEqual(req.status, "temporary")
        self.mgr.post(f"/inquiries/{a.id}/decide/", {"decision": "approved", "decision_date": T})
        req.refresh_from_db()
        a.refresh_from_db(); b.refresh_from_db()
        self.assertEqual((req.status, a.decision, b.decision), ("approved", "approved", "rejected"))
        p = PurchaseRecord.objects.get()
        self.assertEqual((p.supplier_name, p.unit_price, p.payment, p.freight_per_unit), ("تأمین الف", 120000, "2 ماهه", 5000))
        self.assertGreaterEqual(Notification.objects.filter(user=self.akhavan).count(), 4)

        # last purchase and last inquiry are shown for the same item next time, to buyer and manager
        self.new_request(assignee=str(U.objects.get(username="alipour").id), priority="3")
        info = self.mgr.get("/items/lookup/?code=1001008001").json()
        self.assertEqual((info["name"], info["last_purchase"]["supplier"], info["last_purchase"]["unit_price"]), ("شکر", "تأمین الف", 120000))
        self.assertIsNotNone(info["last_inquiry"])
        req2 = Request.objects.order_by("-id").first()
        page = self.ali.get(f"/requests/{req2.id}/")
        self.assertContains(page, "آخرین خریدها")
        self.assertContains(page, "تأمین الف")
        self.assertContains(self.ali.get("/history/?q=شکر"), "تأمین ب")

    def test_reassign_and_cancel(self):
        self.new_request()
        req = Request.objects.get()
        ali = U.objects.get(username="alipour")
        d = {"code": "1001008001", "name": "شکر سفید", "need_date": T, "quantity": "10", "unit": "کیلوگرم", "assignee": str(ali.id), "priority": "2"}
        self.mgr.post(f"/requests/{req.id}/edit/", d)
        req.refresh_from_db()
        self.assertEqual((req.assignee, req.status, req.item.name), (ali, "new", "شکر سفید"))
        self.assertTrue(Notification.objects.filter(user=ali).exists())
        self.assertEqual(self.ali.post(f"/requests/{req.id}/cancel/").status_code, 403)
        self.mgr.post(f"/requests/{req.id}/cancel/")
        req.refresh_from_db()
        self.assertEqual(req.status, "cancelled")
        r = self.new_request(assignee="", priority="9", quantity="-1", need_date="x")
        self.assertContains(r, "تاریخ را به شکل")
        r = self.new_request(assignee="", priority="3")
        self.assertContains(r, "مسئول پیگیری را از فهرست")

    def test_excel_import(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "مسئول پیگیری"
        ws.append(["کد کالا", "شرح کالا", "واحد کالا", "وضعیت", "مسئول\n پیگیری"])
        ws.append([1002001417, "جعبه چای", "عدد", "", "اخوان"])
        ws2 = wb.create_sheet("مواد اولیه")
        ws2.append(["امتیاز", "نام ‌تأمين‌كننده", "گروه کالایی", "برند", "شماره حساب"])
        ws2.append([4, "  چاپ برنا ", "جعبه", "", "123456"])
        ws3 = wb.create_sheet("ملزومات")
        ws3.append(["مشخصات خرید"])
        ws3.append(["ردیف", "تاریخ", "شماره سند", "کد کالا", "نام تامین کننده", "نام کالا سند خرید", "وزن/عدد", "واحد سنجش", "قیمت واحد(ریال)", "کرایه هر واحد(ریال)", "تاریخ فاکتور"])
        ws3.append([1, "1404/12/13", 695, "1002001417", "چاپ برنا", "جعبه طابران", 14662, "عدد", 50950, 120, "1404/12/10"])
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as f:
            wb.save(f.name)
            r = import_workbook(f.name)
            self.assertEqual((r["items"], r["suppliers"], r["purchases"]), (1, 1, 1))
            self.assertEqual(import_workbook(f.name)["purchases"], 0)  # not twice
        it = Item.objects.get(code="1002001417")
        self.assertEqual(it.default_assignee, self.akhavan)
        p = PurchaseRecord.objects.get()
        self.assertEqual((jdate.fmt(p.date), p.unit_price, p.freight_per_unit), ("1404/12/13", 50950, 120))
        r = self.mgr.get("/items/lookup/?code=۱۰۰۲۰۰۱۴۱۷").json()
        self.assertEqual((r["assignee"], r["last_purchase"]["unit_price"]), (self.akhavan.id, 50950))
        self.assertEqual(self.akh.get("/import/").status_code, 403)

    def test_pwa_files(self):
        self.assertEqual(self.client.get("/manifest.webmanifest").status_code, 200)
        self.assertEqual(self.client.get("/sw.js")["Content-Type"], "application/javascript")
        self.assertEqual(self.client.get("/offline/").status_code, 200)
