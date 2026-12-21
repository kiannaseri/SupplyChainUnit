from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core.management import call_command
from django.test import TestCase

from purchasing.models import Defect, Inbound, Item


class InboundWithoutOrder(TestCase):
    def setUp(self):
        call_command("setup_users", verbosity=0)
        self.buyer = User.objects.get(username="pourhasan")
        self.client.force_login(self.buyer)

    def msgs(self, r):
        return [str(m) for m in get_messages(r.wsgi_request)]

    def test_clear_messages_and_values_kept(self):
        r = self.client.post("/inbound/", {"order": "", "item_code": "", "supplier": "x", "ordered_qty": "10"})
        self.assertIn("یک سفارش خرید انتخاب کنید یا کد کالا را بزنید.", self.msgs(r))
        r = self.client.post("/inbound/", {"order": "", "item_code": "1001003061", "supplier": "نوایی", "ordered_qty": "10"})
        self.assertIn("هنوز هیچ کالایی در برنامه نیست", self.msgs(r)[0])
        self.assertContains(r, 'value="نوایی"')  # what was typed is still there
        Item.objects.create(code="1001003061", name="هل سبز درشت", unit="کیلوگرم", kind="raw")
        r = self.client.post("/inbound/", {"order": "", "item_code": "۱۰۰۱۰۰۳۰۶۲", "supplier": "نوایی", "ordered_qty": "10"})
        self.assertIn("کالایی با کد ۱۰۰۱۰۰۳۰۶۲ در برنامه نیست", self.msgs(r)[0])

    def test_all_five_stages(self):
        Item.objects.create(code="1001003061", name="هل سبز درشت", unit="کیلوگرم", kind="raw")
        r = self.client.post("/inbound/", {"order": "", "item_code": "۱۰۰۱۰۰۳۰۶۱", "supplier": "نوایی", "ordered_qty": "100"})
        inb = Inbound.objects.get()
        self.assertRedirects(r, f"/inbound/{inb.id}/")
        self.assertEqual(inb.stage, 1)
        self.assertEqual(inb.qc_group.title, "ادویه و چاشنی")  # QC group from the item name
        page = self.client.get(f"/inbound/{inb.id}/")
        self.assertContains(page, "۲. انطباق محموله")
        self.client.post(f"/inbound/{inb.id}/", {"arrived_at": "1405/09/25 10:00", "gross_qty": "102", "net_qty": "100", "damaged_qty": "3"})
        inb.refresh_from_db()
        self.assertEqual((inb.stage, inb.damage_pct), (2, 3))
        self.client.post(f"/inbound/{inb.id}/", {"visual_ok": "1"})
        inb.refresh_from_db()
        self.assertEqual(inb.stage, 3)
        self.client.post(f"/inbound/{inb.id}/", {"qc_group": inb.qc_group.key, "qv_3": "11", "ql_3": "حداکثر ۱۲", "lab_result": "pass"})
        inb.refresh_from_db()
        self.assertEqual(inb.stage, 4)
        self.client.post(f"/inbound/{inb.id}/", {"act": "decide", "decision": "accepted"})
        inb.refresh_from_db()
        self.assertEqual(inb.stage, 4)  # a buyer cannot decide
        self.client.force_login(User.objects.get(username="tadayon"))
        self.client.post(f"/inbound/{inb.id}/", {"act": "decide", "decision": "concession", "decision_note": "رطوبت کمی بالا"})
        inb.refresh_from_db()
        self.assertEqual((inb.stage, inb.decision), (5, "concession"))
        self.assertTrue(Defect.objects.filter(inbound=inb).exists())  # 3% damage opened a defect file


class ImportReleasesFile(TestCase):
    """On Windows an Excel file left open cannot be deleted (WinError 32) — every import must close it."""

    def test_no_open_handle_after_import(self):
        import os
        import tempfile

        import openpyxl

        from purchasing.excel_import import import_workbook
        call_command("setup_users", verbosity=0)
        self.client.force_login(User.objects.get(username="tadayon"))
        wb = openpyxl.Workbook()
        wb.active.append(["کد کالا", "نام کالا", "واحد"])
        wb.active.append(["1001003061", "هل سبز درشت", "کیلوگرم"])
        path = tempfile.mktemp(suffix=".xlsx")
        wb.save(path)
        import_workbook(path)

        def open_paths():
            d = "/proc/self/fd"
            return {os.path.realpath(os.path.join(d, f)) for f in os.listdir(d)} if os.path.isdir(d) else set()
        self.assertNotIn(os.path.realpath(path), open_paths())
        with open(path, "rb") as f:
            r = self.client.post("/import/", {"file": f})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(Item.objects.filter(code="1001003061").exists())
