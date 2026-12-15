from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.home, name="home"),
    path("requests/", v.request_list, name="requests"),
    path("requests/new/", v.request_new, name="request_new"),
    path("requests/<int:pk>/", v.request_detail, name="request_detail"),
    path("requests/<int:pk>/edit/", v.request_edit, name="request_edit"),
    path("requests/<int:pk>/send/", v.request_send, name="request_send"),
    path("requests/<int:pk>/cancel/", v.request_cancel, name="request_cancel"),
    path("inquiries/<int:pk>/delete/", v.inquiry_delete, name="inquiry_delete"),
    path("inquiries/<int:pk>/decide/", v.inquiry_decide, name="inquiry_decide"),
    path("items/lookup/", v.item_lookup, name="item_lookup"),
    path("history/", v.history_page, name="history"),
    path("import/", v.import_page, name="import"),
    path("notifications/", v.notifications, name="notifications"),
    path("notifications/poll/", v.notifications_poll, name="notifications_poll"),
    path("notifications/<int:pk>/", v.notification_open, name="notification_open"),
    path("sw.js", v.service_worker),
    path("manifest.webmanifest", v.manifest),
    path("offline/", v.offline),
]
