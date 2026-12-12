from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path, re_path
from core import views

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
    path("api/<str:collection>/", views.collection),
    path("api/<str:collection>/<str:rid>", views.record),
    re_path(r"^$", views.app),
]
