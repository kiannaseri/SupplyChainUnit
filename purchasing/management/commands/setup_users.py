"""Creates the two roles and the four accounts (first run only). Passwords are random, printed once and saved to
data/initial-passwords.txt on this computer (never in git). Run again with --reset NAME to give someone a new password."""
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand

from purchasing.services import BUYER, MANAGER

PEOPLE = [  # username, last name, role
    ("tadayon", "تدین", MANAGER),
    ("pourhasan", "پورحسن", BUYER),
    ("akhavan", "اخوان", BUYER),
    ("alipour", "علی‌پور", BUYER),
]


def new_password():
    return "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))


class Command(BaseCommand):
    help = "ساخت نقش‌ها و حساب‌های مدیر و مسئولان پیگیری"

    def add_arguments(self, parser):
        parser.add_argument("--reset", nargs="*", default=[], help="usernames whose password should be renewed")

    def handle(self, *args, reset, **kw):
        User = get_user_model()
        groups = {g: Group.objects.get_or_create(name=g)[0] for g in (MANAGER, BUYER)}
        lines = []
        for username, last, role in PEOPLE:
            u, made = User.objects.get_or_create(username=username, defaults={"last_name": last})
            if made or username in reset:
                pw = new_password()
                u.set_password(pw)
                u.is_staff = u.is_superuser = role == MANAGER  # the manager can also manage users at /admin/
                u.save()
                lines.append(f"{last} ({'مدیر' if role == MANAGER else 'مسئول پیگیری'}): نام کاربری {username}  رمز {pw}")
            u.groups.add(groups[role])
        if lines:
            f = settings.DATA_DIR / "initial-passwords.txt"
            with open(f, "a", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            self.stdout.write("\n".join(lines))
            self.stdout.write(f"(این رمزها در {f} هم ذخیره شد؛ بعد از اولین ورود، هر کس رمزش را از «تغییر رمز» عوض کند.)")
        else:
            self.stdout.write("حساب‌ها از قبل ساخته شده‌اند.")
