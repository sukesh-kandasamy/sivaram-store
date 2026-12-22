from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("", views.home, name="home"),
    path("signin/", views.SigninView.as_view(), name="login"),
    path("signup/", views.signup, name="signup"),
    path("google/", views.google_signin, name="google"),
    path("google/finish/", views.google_finish, name="google_finish"),
    path("signout/", LogoutView.as_view(), name="logout"),
    path("profile/", views.profile_edit, name="profile"),
    path("password/", views.password_change, name="password"),
    path("delete/", views.account_delete, name="delete"),
    path("addresses/", views.addresses, name="addresses"),
    path("addresses/new/", views.address_form, name="address_add"),
    path("addresses/<int:pk>/edit/", views.address_form, name="address_edit"),
    path("addresses/<int:pk>/delete/", views.address_delete, name="address_delete"),
]
