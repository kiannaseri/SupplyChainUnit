from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

PAGES = ["/dashboard/", "/mrp/", "/requests/", "/inquiries/", "/orders/", "/samples/", "/inbound/",
         "/defects/", "/outsource/", "/suppliers/", "/evaluation/", "/evaluation/?tab=b",
         "/work-report/", "/reminders/", "/reports/", "/history/", "/notifications/"]


class AllTabs(TestCase):
    def setUp(self):
        call_command("setup_users", verbosity=0)

    def test_every_tab_renders_for_manager_and_buyer(self):
        for name in ("tadayon", "pourhasan"):
            self.client.force_login(User.objects.get(username=name))
            for url in PAGES:
                with self.subTest(user=name, url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get("/mrp/plan/").status_code, 403)

    def test_manager_only_pages(self):
        self.client.force_login(User.objects.get(username="tadayon"))
        for url in ("/mrp/plan/", "/requests/new/"):
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_reminder_fires_into_notification(self):
        from purchasing import ops
        from purchasing.models import Notification
        import jdatetime
        from django.utils import timezone
        u = User.objects.get(username="pourhasan")
        past = timezone.localtime() - timezone.timedelta(minutes=2)
        due = jdatetime.datetime.fromgregorian(datetime=past.replace(tzinfo=None)).strftime("%Y/%m/%d %H:%M")
        ops.save_reminder(u, {"title": "پیگیری تست", "due_at": due, "repeat": ""})
        ops.fire_due(u)
        self.assertTrue(Notification.objects.filter(user=u, text__contains="پیگیری تست").exists())
