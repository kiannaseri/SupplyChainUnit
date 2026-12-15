from django.contrib import admin

from .models import Inquiry, Item, Notification, PurchaseRecord, Request, Supplier

admin.site.site_header = "واحد تأمین و خرید — مدیریت"
admin.site.register(Item, list_display=("code", "name", "unit", "default_assignee"), search_fields=("code", "name"))
admin.site.register(Supplier, list_display=("name", "group", "phone"), search_fields=("name",))
admin.site.register(Request, list_display=("number", "item", "assignee", "priority", "status"), list_filter=("status", "assignee"))
admin.site.register(Inquiry, list_display=("request", "supplier", "unit_price", "decision"))
admin.site.register(PurchaseRecord, list_display=("item", "date", "supplier_name", "unit_price", "source"), search_fields=("item__code", "supplier_name"))
admin.site.register(Notification, list_display=("user", "text", "created_at", "read_at"))
