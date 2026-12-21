from django.core.management.base import BaseCommand

from purchasing.excel_import import import_workbook


class Command(BaseCommand):
    help = "ورود کالا، تأمین‌کننده و سابقه‌ی خرید از یک یا چند فایل اکسل"

    def add_arguments(self, parser):
        parser.add_argument("files", nargs="+")

    def handle(self, *args, files, **kw):
        for f in files:
            r = import_workbook(f)
            self.stdout.write(f"{f}: " + ", ".join(f"{k}={v}" for k, v in r.items() if k != "sheets") + " — " + ", ".join(r.get("sheets", [])))
