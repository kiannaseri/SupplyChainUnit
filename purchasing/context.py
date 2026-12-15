from . import jdate
from .services import is_manager


def common(request):
    u = request.user
    return {"is_manager": is_manager(u) if u.is_authenticated else False, "today": jdate.today_str()}
