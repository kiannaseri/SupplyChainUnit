import tempfile

import openpyxl
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from purchasing import qc
from purchasing.excel_import import import_workbook
from purchasing.models import Inbound, Item, QcGroup, Sample, Supplier


class QcGroups(TestCase):
    def setUp(self):
        call_command("setup_users", verbosity=0)
        self.buyer = User.objects.get(username="pourhasan")
        self.manager = User.objects.get(username="tadayon")
        self.client.force_login(self.buyer)

    def test_groups_from_the_file(self):
        self.assertEqual(QcGroup.objects.count(), 18)
        spice = QcGroup.objects.get(title="ادویه و چاشنی")
        self.assertEqual(len(spice.pre_checks), 4)
        self.assertEqual([t["title"] for t in spice.post_tests][3], "رطوبت")
        self.assertEqual(spice.post_tests[3]["unit"], "٪")

    def test_evaluate(self):
        self.assertEqual(qc.evaluate("11.5", "حداکثر ۱۲"), "pass")
        self.assertEqual(qc.evaluate("۱۳", "حداکثر 12"), "fail")
        self.assertEqual(qc.evaluate("30", "حداقل ۳۲"), "fail")
        self.assertEqual(qc.evaluate("10.5", "10-12"), "pass")
        self.assertEqual(qc.evaluate("مطابق", "مطابق نمونه"), "")
        self.assertEqual(qc.evaluate("5", "≤4"), "fail")

    def test_guess(self):
        mk = lambda n, sub="": Item.objects.create(code=str(Item.objects.count() + 10), name=n, group_sub=sub)  # noqa: E731
        self.assertEqual(qc.guess(mk("جعبه دمنوش گیاهی گل گاوزبان"))[0].title, "جعبه و باکس")
        self.assertEqual(qc.guess(mk("سلفون شرینک عرض 35"))[0].title, "سلفون (رولی، ترس، شرینک، پاکتی)")
        self.assertEqual(qc.guess(mk("هر چیزی", "پاکت زعفران"))[0].title, "کارت و پاکت و استند زعفران")
        self.assertEqual(qc.guess(mk("لوبیا چیتی"))[0].title, "حبوبات و غلات")

    def test_import_grouping_workbook(self):
        Item.objects.create(code="1001003061", name="هل سبز درشت")
        Item.objects.create(code="1002000001", name="سلفون شرینک عرض 35 سانتیمتر")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "لیست کالاها"
        ws.append(["ردیف", "نام کالا", "گروه اصلی", "زیرگروه", "خانواده محصول", "کد گروه"])
        ws.append([1, "هل سبز  درشت", "مواد اولیه خام", "ادویه و چاشنی", "ادویه و چاشنی", "01-01"])
        ws.append([2, "سلفون شرینک عرض 35 سانتیمتر", "مواد بسته‌بندی", "سلفون شرینک", "عمومی", "04-10"])
        ws.append([3, "کالای جدید که نیست", "مواد بسته‌بندی", "لیبل", "عمومی", "04-18"])
        t = wb.create_sheet("آزمون و کنترل کیفیت")
        t.append(["ردیف", "گروه کالایی", "گروه اصلی", "مرحله", "نوع بررسی", "عنوان", "شرح و معیار پذیرش"])
        t.append([1, "ادویه و چاشنی", "مواد اولیه خام", "قبل از خرید", "مستندات", "اعتبار تأمین‌کننده", "مجوز"])
        t.append([2, "ادویه و چاشنی", "مواد اولیه خام", "آزمون کنترل کیفیت (بعد از خرید)", "شیمیایی", "رطوبت", "مطابق استاندارد"])
        path = tempfile.mktemp(suffix=".xlsx")
        wb.save(path)
        out = import_workbook(path)["qc"]
        self.assertEqual(out["items"], 2)
        self.assertEqual(out["not_found"], ["کالای جدید که نیست"])
        it = Item.objects.get(code="1001003061")
        self.assertEqual((it.qc_group.title, it.group_code), ("ادویه و چاشنی", "01-01"))
        self.assertEqual(Item.objects.get(code="1002000001").qc_group.title, "سلفون (رولی، ترس، شرینک، پاکتی)")
        spice = QcGroup.objects.get(title="ادویه و چاشنی")
        self.assertEqual([t["title"] for t in spice.post_tests], ["رطوبت"])  # refreshed from the file
        self.assertEqual(spice.post_tests[0]["unit"], "٪")  # unit kept

    def _inbound(self):
        it = Item.objects.create(code="1001003061", name="هل سبز درشت", kind="raw")
        return Inbound.objects.create(number=1, item=it, supplier=Supplier.objects.create(name="نوایی"), ordered_qty=100, created_by=self.buyer,
                                      arrived_at="2026-12-20 10:00+03:30", net_qty=100, visual_ok=True, stage=3)

    def test_inbound_lab_stage(self):
        inb = self._inbound()
        g = QcGroup.objects.get(title="ادویه و چاشنی")
        page = self.client.get(f"/inbound/{inb.id}/")
        self.assertContains(page, "آزمون‌های کنترل کیفیت بعد از ورود بار")
        r = self.client.post(f"/inbound/{inb.id}/", {"qc_group": g.key, "qv_3": "13", "ql_3": "حداکثر ۱۲", "lab_result": "fail"})
        inb.refresh_from_db()
        self.assertEqual(inb.stage, 3)  # «مردود» without a note is refused
        self.client.post(f"/inbound/{inb.id}/", {"qc_group": g.key, "qv_3": "13", "ql_3": "حداکثر ۱۲", "lab_result": "fail",
                                                 "lab_note": "رطوبت بالا، مرجوع شود", "lab_inspector": "خانم احمدی"})
        inb.refresh_from_db()
        self.assertEqual(inb.qc_results["رطوبت"], {"value": "13", "limit": "حداکثر ۱۲", "status": "fail", "note": "", "unit": "٪"})
        self.assertEqual((inb.stage, inb.lab_result), (4, "fail"))
        self.assertEqual(Item.objects.get(pk=inb.item_id).qc_group, g)
        self.client.force_login(self.manager)
        self.client.post(f"/inbound/{inb.id}/", {"act": "decide", "decision": "accepted"})
        inb.refresh_from_db()
        self.assertEqual(inb.stage, 4)  # a failed load cannot be simply accepted
        self.client.post(f"/inbound/{inb.id}/", {"act": "decide", "decision": "returned", "decision_note": "رطوبت"})
        inb.refresh_from_db()
        self.assertEqual(inb.decision, "returned")
        # next load of the same item: limits come back
        nxt = Inbound.objects.create(number=2, item=inb.item, supplier=inb.supplier, ordered_qty=50, created_by=self.buyer)
        self.assertEqual(qc.last_limits(nxt.item, g, nxt.id), {"رطوبت": "حداکثر ۱۲"})
        self.assertContains(self.client.get("/inbound/"), "درصد مردودی")

    def test_sample_pre_checks(self):
        Item.objects.create(code="1001003061", name="هل سبز درشت", kind="raw")
        g = QcGroup.objects.get(title="ادویه و چاشنی")
        self.client.post("/samples/", {"item_code": "1001003061", "profile": "Cardamom", "code": "SC-1", "received_date": "1405/09/28",
                                       "supplier": "نوایی", "title": "هل", "result": "", "qc_group": g.key,
                                       "p_s_0": "ok", "p_s_1": "partial", "p_n_1": "مش در سفارش نیامده"})
        s = Sample.objects.get(code="SC-1")
        self.assertEqual(s.pre_checks["اعتبار تأمین‌کننده"]["status"], "ok")
        self.assertEqual(s.pre_checks[g.pre_checks[1]["title"]], {"status": "partial", "note": "مش در سفارش نیامده"})
        d = self.client.get("/tests/match/?code=1001003061").json()
        self.assertEqual(d["qc_group"], g.key)
