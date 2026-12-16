import shutil
import tempfile
from io import BytesIO

import openpyxl
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from PIL import Image

from purchasing import testing
from purchasing.excel_import import import_workbook
from purchasing.models import Defect, Inbound, Item, Photo, Sample, StockReturn, Supplier, TestProfile

MEDIA = tempfile.mkdtemp()


def jpeg_with_gps(size=(2400, 1800)):
    img = Image.new("RGB", size, "orange")
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (35.0, 41.0, 0.0)}  # GPS block
    exif[0x0112] = 1
    buf = BytesIO()
    img.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


@override_settings(MEDIA_ROOT=MEDIA)
class TestGroupsAndPhotos(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        call_command("setup_users", verbosity=0)
        self.manager = User.objects.get(username="tadayon")
        self.buyer = User.objects.get(username="pourhasan")
        Item.objects.create(code="1003000010", name="اسانس جامد وانیل", unit="کیلوگرم", kind="raw")
        Item.objects.create(code="1002001107", name="جعبه دمنوش گیاهی گل گاو زبان", unit="عدد", kind="packaging")
        Item.objects.create(code="1001007041", name="کریمر گلشاد", unit="کیلوگرم", kind="raw")
        Item.objects.create(code="2131000001", name="دمنوش آماده لاغری", unit="کیلوگرم", kind="product")

    def test_profiles_loaded_from_archive(self):
        self.assertGreaterEqual(TestProfile.objects.count(), 29)
        cocoa = TestProfile.objects.get(key="Cocoa")
        self.assertIn("بررسی ظاهری", [s["title"] for s in cocoa.sections])
        self.assertEqual(testing.kind_for("1002001107", "جعبه"), "packaging")
        self.assertEqual(testing.kind_for("1001003061", "هل"), "raw")
        self.assertEqual(testing.kind_for("3000101", "چای 450 گرمی"), "product")

    def test_item_picks_its_tests(self):
        g = lambda code: testing.guess(Item.objects.get(code=code))[0].key  # noqa: E731
        self.assertEqual(g("1003000010"), "Vanilla")
        self.assertEqual(g("1002001107"), "packaging")
        self.assertEqual(g("1001007041"), "creamer")
        self.assertEqual(g("2131000001"), "final-product")
        self.client.force_login(self.buyer)
        d = self.client.get("/tests/match/?code=1002001107").json()
        self.assertEqual((d["item"]["kind"], d["profile"]), ("packaging", "packaging"))

    def test_sample_with_group_tests_and_learning(self):
        self.client.force_login(self.buyer)
        p = TestProfile.objects.get(key="creamer")
        sec = [s["title"] for s in p.sections].index("بررسی ظاهری")
        r = self.client.post("/samples/", {"item_code": "1001007041", "profile": "packaging", "code": "SC-900", "received_date": "1405/09/20",
                                           "supplier": "گلشاد", "title": "کریمر", "result": "approved",
                                           f"t_{sec}_0": "سفید طبیعی"})
        s = Sample.objects.get(code="SC-900")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(s.profile.key, "packaging")  # the user's choice wins over the suggestion
        self.assertEqual(Item.objects.get(code="1001007041").test_profile.key, "packaging")  # learned for next time
        s.delete()
        Item.objects.filter(code="1001007041").update(test_profile=None)
        self.client.post("/samples/", {"item_code": "1001007041", "profile": "creamer", "code": "SC-901", "received_date": "1405/09/20",
                                       "supplier": "گلشاد", "title": "کریمر", "result": "approved", f"t_{sec}_0": "سفید طبیعی"})
        s = Sample.objects.get(code="SC-901")
        self.assertEqual(s.answers["بررسی ظاهری"]["رنگ"], "سفید طبیعی")
        self.assertEqual(self.client.get(f"/samples/{s.id}/").status_code, 200)

    def test_inbound_uses_lab_measures(self):
        self.client.force_login(self.buyer)
        it = Item.objects.get(code="1003000010")
        inb = Inbound.objects.create(number=1, item=it, supplier=Supplier.objects.create(name="جوهر طعم"), ordered_qty=100, created_by=self.buyer)
        lab = TestProfile.objects.get(key="lab-bulk")
        self.client.post(f"/inbound/{inb.id}/", {"profile": "lab-bulk", "t_0_0": "11.2", "s_0_0": "12", "arrived_at": "1405/09/20 10:00",
                                                 "net_qty": "100", "visual_ok": "1"})
        inb.refresh_from_db()
        self.assertEqual(inb.profile, lab)
        self.assertEqual(inb.answers[lab.sections[0]["title"]]["رطوبت"], {"v": "11.2", "std": "12"})
        self.assertEqual(inb.stage, 4)

    def test_archive_import(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "creamer"
        ws["A1"] = "فرم ثبت نتیجه نمونه"
        ws["A2"], ws["G2"], ws["L2"] = "1-اطلاعات نمونه", "2-بررسی ظاهری", "6-نتیجه گیری نهایی"
        ws.merge_cells("A2:F2"), ws.merge_cells("G2:K2"), ws.merge_cells("L2:N2")
        for i, h in enumerate(["ردیف", "تاریخ دریافت", "کد نمونه", "برند/تامین کننده", "تاریخ تولید", "اسم دقیق نمونه",
                               "رنگ", "یکنواختی", "وجود کلوخه", "بو", "نظر کلی", "تایید/عدم تایید", "توضیحات تکمیلی", "Analysis report"], 1):
            ws.cell(3, i, h)
        ws.append([1, "1404.02.28", "NDC-1", "گلشاد", "", "NON DAIRY CREAMER", "سفید طبیعی", "مناسب", "فاقد کلوخه", "طبیعی", "تایید", "عدم تایید", "ضعیف بود", ""])
        for name in ("fomer", "Cocoa"):
            wb.create_sheet(name)
        path = tempfile.mktemp(suffix=".xlsx")
        wb.save(path)
        out = import_workbook(path)
        self.assertEqual(out["samples"], 1)
        s = Sample.objects.get(code="NDC-1")
        self.assertEqual((s.result, s.profile.key, s.supplier.name), ("rejected", "creamer", "گلشاد"))
        self.assertEqual(s.answers["بررسی ظاهری"]["رنگ"], "سفید طبیعی")
        self.assertEqual(import_workbook(path)["samples"], 0)  # running again adds nothing

    def test_defect_photos_camera_and_gallery(self):
        self.client.force_login(self.buyer)
        files = [SimpleUploadedFile("cam.jpg", jpeg_with_gps(), "image/jpeg"), SimpleUploadedFile("g.png", self._png(), "image/png")]
        r = self.client.post("/defects/", {"act": "new", "item_code": "1002001107", "cause": "print", "problem": "باز شدن چسب", "photos": files})
        d = Defect.objects.get()
        self.assertEqual(r.status_code, 302)
        self.assertEqual(d.photos.count(), 2)
        ph = d.photos.first()
        self.assertLessEqual(max(ph.width, ph.height), 1600)
        with Image.open(ph.image.path) as im:
            self.assertNotIn(0x8825, im.getexif())  # phone location removed
        self.assertEqual(self.client.get(f"/photos/{ph.id}/").status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get(f"/photos/{ph.id}/").status_code, 302)  # not public

    def test_bad_file_and_return_photos(self):
        self.client.force_login(self.buyer)
        r = self.client.post("/defects/", {"act": "new", "item_code": "1002001107", "cause": "print", "problem": "x",
                                           "photos": [SimpleUploadedFile("a.jpg", b"not an image", "image/jpeg")]})
        self.assertEqual(Defect.objects.count(), 0)  # nothing half-saved
        self.client.post("/defects/", {"act": "return", "kind": "to_supplier", "item_code": "1002001107", "quantity": "50", "supplier": "آریا کارتن",
                                       "reason": "چاپ ناقص", "photos": [SimpleUploadedFile("r.jpg", jpeg_with_gps((800, 600)), "image/jpeg")]})
        rt = StockReturn.objects.get()
        self.assertEqual(rt.photos.count(), 1)
        ph = Photo.objects.get()
        self.client.force_login(User.objects.get(username="akhavan"))
        self.client.post("/defects/", {"act": "del_photo", "photo": ph.id})
        self.assertTrue(Photo.objects.filter(pk=ph.pk).exists())  # another buyer cannot delete it
        self.client.force_login(self.manager)
        self.client.post("/defects/", {"act": "del_photo", "photo": ph.id})
        self.assertFalse(Photo.objects.filter(pk=ph.pk).exists())

    def test_manager_edits_a_group(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get("/samples/profiles/").status_code, 200)
        p = TestProfile.objects.get(key="packaging")
        self.client.post(f"/samples/profiles/{p.id}/", {"title": p.title, "kind": "packaging", "active": "1",
                                                        "body": "## ابعاد\nطول | میلی‌متر\nضخامت: ۳۰۰ / ۳۵۰"})
        p.refresh_from_db()
        self.assertEqual(p.sections, [{"title": "ابعاد", "fields": [{"name": "طول", "suggest": [], "measure": True, "unit": "میلی‌متر"},
                                                                     {"name": "ضخامت", "suggest": ["۳۰۰", "۳۵۰"]}]}])
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.get("/samples/profiles/").status_code, 403)

    @staticmethod
    def _png():
        buf = BytesIO()
        Image.new("RGBA", (300, 200), (0, 0, 255, 128)).save(buf, "PNG")
        return buf.getvalue()
