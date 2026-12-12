from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path, re_path
from core import views
from mail import views as mv

admin.site.site_header = "CRM Ninja admin"
admin.site.site_title = "CRM Ninja"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("api/me", views.me),
    path("api/users", views.users),
    path("api/prefs", views.prefs),
    path("api/config/main", views.config),
    path("api/admin/users", views.admin_users),
    path("api/admin/users/<int:uid>", views.admin_user),
    path("api/admin/teams", views.admin_teams),
    path("api/admin/teams/<int:tid>", views.admin_team),
    path("api/admin/settings", views.admin_settings),
    path("api/admin/audit", views.admin_audit),
    path("app/email.js", views.email_js),
    path("api/mail/meta", mv.meta),
    path("api/mail/accounts", mv.accounts),
    path("api/mail/accounts/<int:aid>", mv.account),
    path("api/mail/accounts/<int:aid>/test", mv.account_test),
    path("api/mail/accounts/<int:aid>/sync", mv.account_sync),
    path("api/mail/settings", mv.mail_settings),
    path("api/mail/threads", mv.threads),
    path("api/mail/thread", mv.thread),
    path("api/mail/messages/<int:mid>", mv.message),
    path("api/mail/lead/<str:lead_id>", mv.lead_mail),
    path("api/mail/send", mv.send),
    path("api/mail/preview", mv.preview),
    path("api/mail/templates", mv.templates),
    path("api/mail/templates/<int:tid>", mv.template),
    path("api/mail/campaigns", mv.campaigns),
    path("api/mail/campaigns/<int:cid>", mv.campaign),
    path("api/mail/campaigns/<int:cid>/enroll", mv.campaign_enroll),
    path("api/mail/campaigns/<int:cid>/action", mv.campaign_action),
    path("api/mail/suppressions", mv.suppressions),
    path("e/o/<uuid:token>.gif", mv.track_open),
    path("e/c/<uuid:token>", mv.track_click),
    path("e/u/<uuid:token>", mv.unsubscribe),
    path("api/<str:collection>/", views.collection),
    path("api/<str:collection>/<str:rid>", views.record),
    re_path(r"^$", views.app),
]
