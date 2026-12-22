from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.conf import settings
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from orders.models import StoreSettings

from .forms import AddressForm, ProfileForm, SigninForm, SignupForm, StyledPasswordChangeForm
from .models import Address, Profile


def _safe_next(request, default="accounts:home"):
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, {request.get_host()}, require_https=request.is_secure()):
        return nxt
    return default


class SigninView(LoginView):
    template_name = "accounts/signin.html"
    form_class = SigninForm
    redirect_authenticated_user = True


def signup(request):
    if request.user.is_authenticated:
        return redirect(_safe_next(request))
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend="accounts.backends.PhoneOrEmailBackend")
        messages.success(request, _("Welcome, %(name)s! Your account is ready.") % {"name": user.first_name})
        return redirect(_safe_next(request))
    return render(request, "accounts/signup.html", {"form": form, "next": _safe_next(request, "")})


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
    form = StyledPasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        messages.success(request, _("Password changed."))
        return redirect("accounts:home")
    return render(request, "accounts/form_page.html", {
        "form": form, "title": _("Change password"), "submit": _("Change password"), "back": "accounts:home"})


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
