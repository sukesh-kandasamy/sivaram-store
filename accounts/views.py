import logging

from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from orders.models import StoreSettings

from .forms import (AddressForm, DeleteAccountForm, GoogleFinishForm, ProfileForm, SigninForm, SignupForm, StyledPasswordChangeForm,
                    StyledSetPasswordForm)
from .models import Address, Profile


def _safe_next(request, default="accounts:home"):
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, {request.get_host()}, require_https=request.is_secure()):
        return nxt
    return default


log = logging.getLogger(__name__)
BACKEND = "accounts.backends.PhoneOrEmailBackend"
GOOGLE_SESSION_KEY = "google_signup"


class SigninView(LoginView):
    template_name = "accounts/signin.html"
    form_class = SigninForm
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        return super().get_context_data(google_client_id=settings.GOOGLE_CLIENT_ID, **kwargs)


# ---- Sign in with Google ----
def _verify_google_token(credential):
    """Return Google's checked claims for this sign-in, or None if the token isn't valid for this shop."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token
    try:
        claims = id_token.verify_oauth2_token(credential, google_requests.Request(), settings.GOOGLE_CLIENT_ID,
                                              clock_skew_in_seconds=10)
    except ValueError as exc:
        log.warning("Google sign-in token rejected: %s", exc)
        return None
    if not claims.get("email") or not claims.get("email_verified"):
        return None
    return claims


@require_POST
def google_signin(request):
    """The Google button posts its sign-in token here (with the page's CSRF token)."""
    if not settings.GOOGLE_CLIENT_ID:
        return JsonResponse({"error": _("Google sign-in is not set up.")}, status=404)
    claims = _verify_google_token(request.POST.get("credential", ""))
    if claims is None:
        return JsonResponse({"error": _("Google sign-in didn't work. Please try again.")}, status=400)
    email = claims["email"].lower()
    users = list(get_user_model().objects.filter(email__iexact=email)[:2])
    if len(users) == 1:
        user = users[0]
        if user.is_staff or not user.is_active:
            # the shop's admin logins stay password-only
            return JsonResponse({"error": _("Please sign in to this account with your password.")}, status=403)
        login(request, user, backend=BACKEND)
        return JsonResponse({"redirect": resolve_url(_safe_next(request))})  # an address, not a view name
    if len(users) > 1:
        return JsonResponse({"error": _("Please sign in with your mobile number and password.")}, status=409)
    # New customer: keep Google's details for a moment and ask for their mobile number.
    request.session[GOOGLE_SESSION_KEY] = {"email": email, "name": claims.get("name", ""),
                                           "next": _safe_next(request, "")}
    return JsonResponse({"redirect": reverse("accounts:google_finish")})


def google_finish(request):
    pending = request.session.get(GOOGLE_SESSION_KEY)
    if request.user.is_authenticated or not pending:
        return redirect("accounts:login")
    form = GoogleFinishForm(request.POST or None, initial={"full_name": pending["name"]})
    if request.method == "POST" and form.is_valid():
        if get_user_model().objects.filter(email__iexact=pending["email"]).exists():
            del request.session[GOOGLE_SESSION_KEY]  # someone made this account meanwhile; just sign in again
            return redirect("accounts:login")
        user = form.save(email=pending["email"])
        nxt = pending.get("next") or "accounts:home"
        login(request, user, backend=BACKEND)  # starts a fresh session, which also drops the pending details
        messages.success(request, _("Welcome, %(name)s! Your account is ready.") % {"name": user.first_name})
        return redirect(nxt)
    return render(request, "accounts/form_page.html", {
        "form": form, "title": _("One last step"), "submit": _("Create my account"), "back": "accounts:login",
        "busy": _("Creating your account…"),
        "note": _("Signed in with Google as %(email)s.") % {"email": pending["email"]}})


def signup(request):
    if request.user.is_authenticated:
        return redirect(_safe_next(request))
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend=BACKEND)
        messages.success(request, _("Welcome, %(name)s! Your account is ready.") % {"name": user.first_name})
        return redirect(_safe_next(request))
    return render(request, "accounts/signup.html", {"form": form, "next": _safe_next(request, ""),
                                                    "google_client_id": settings.GOOGLE_CLIENT_ID})


def _profile(user):
    try:
        return user.profile
    except Profile.DoesNotExist:
        return None


@login_required
def home(request):
    recent = request.user.orders.prefetch_related("items")[:3]
    menu = [
        (reverse("orders:list"), "receipt", _("My orders"), _("Track, view or cancel orders")),
        (reverse("accounts:addresses"), "pin", _("Saved addresses"), _("Manage delivery addresses")),
        (reverse("accounts:profile"), "user", _("Edit profile"), _("Name, mobile and email")),
        (reverse("accounts:password"), "lock", _("Change password"), _("Keep your account safe")),
    ]
    if settings.STORE_PHONE:
        menu.append((f"tel:{settings.STORE_PHONE}", "phone", _("Call the shop"), settings.STORE_PHONE))
    stats = {"orders": request.user.orders.count(), "addresses": request.user.addresses.count(),
             "active": request.user.orders.exclude(status__in=["completed", "cancelled"]).count()}
    email_user, at, email_domain = request.user.email.partition("@")
    return render(request, "accounts/home.html", {"profile": _profile(request.user), "recent_orders": recent,
                                                  "account_menu": menu, "stats": stats,
                                                  # split so a long email wraps at the @ on phones
                                                  "email_user": email_user, "email_domain": at + email_domain})


@login_required
def profile_edit(request):
    profile = getattr(request.user, "profile", None)
    initial = {"full_name": request.user.get_full_name(), "email": request.user.email,
               "phone": profile.phone if profile else ""}
    form = ProfileForm(request.POST or None, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Profile updated. Use your new number next time you sign in.")
                         if form.phone_changed else _("Profile updated."))
        return redirect("accounts:home")
    return render(request, "accounts/form_page.html", {
        "form": form, "title": _("Edit profile"), "submit": _("Save changes"), "back": "accounts:home",
        "reveal_with_phone": "current_password", "old_phone": form.old_phone})


@login_required
def password_change(request):
    form_class = StyledPasswordChangeForm if request.user.has_usable_password() else StyledSetPasswordForm
    form = form_class(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        messages.success(request, _("Password changed."))
        return redirect("accounts:home")
    return render(request, "accounts/form_page.html", {
        "form": form, "title": _("Change password"), "submit": _("Change password"), "back": "accounts:home"})


# Orders that are finished; anything else is still being prepared, delivered or waiting for pickup.
FINISHED_ORDER_STATUSES = ["delivered", "collected", "cancelled"]


@login_required
def account_delete(request):
    """Customers can erase their account: login, profile, saved addresses and all their orders."""
    user = request.user
    if user.is_staff or user.is_superuser:
        messages.error(request, _("Shop staff accounts can only be removed by the shop owner."))
        return redirect("accounts:home")
    open_orders = user.orders.exclude(status__in=FINISHED_ORDER_STATUSES)
    form = DeleteAccountForm(request.POST if request.method == "POST" else None, user=user)  # may have no fields
    if request.method == "POST" and not open_orders.exists() and form.is_valid():
        with transaction.atomic():
            user.orders.all().delete()  # their items and history go with them
            user.delete()               # profile and saved addresses go with the account
        logout(request)
        messages.success(request, _("Your account and order history have been deleted. Thank you for shopping with us."))
        return redirect("catalog:home")
    return render(request, "accounts/delete.html", {
        "form": form, "open_orders": open_orders, "order_count": user.orders.count(),
        "address_count": user.addresses.count()})


# ---- addresses ----
@login_required
def addresses(request):
    return render(request, "accounts/addresses.html", {"addresses": request.user.addresses.all()})


@login_required
def address_form(request, pk=None):
    address = get_object_or_404(Address, pk=pk, user=request.user) if pk else None
    if address is None:
        profile = _profile(request.user)
        initial = {"full_name": request.user.get_full_name(), "phone": profile.phone if profile else ""}
    else:
        initial = None
    form = AddressForm(request.POST or None, instance=address, initial=initial,
                       store_settings=StoreSettings.get())
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.user = request.user
        obj.save()
        messages.success(request, _("Address saved."))
        return redirect(_safe_next(request, "accounts:addresses"))
    return render(request, "accounts/address_form.html", {
        "form": form, "address": address, "next": _safe_next(request, "")})


@login_required
@require_POST
def address_delete(request, pk):
    address = get_object_or_404(Address, pk=pk, user=request.user)
    was_default = address.is_default
    address.delete()
    if was_default:
        nxt = request.user.addresses.first()
        if nxt:
            nxt.is_default = True
            nxt.save()
    messages.success(request, _("Address removed."))
    return redirect("accounts:addresses")
