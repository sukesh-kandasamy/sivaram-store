from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import GroupAdmin as DjangoGroupAdmin, UserAdmin as DjangoUserAdmin
from django.contrib.auth.models import Group, User
from django.db.models import Count, Q, Sum
from unfold.admin import ModelAdmin, TabularInline
from unfold.decorators import display
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm
from unfold.widgets import UnfoldAdminSelectWidget

from catalog.admin_ui import icon_text, initials, money, when

from orders.roles import HELPERS

from .models import Address, Profile

admin.site.unregister(User)
admin.site.unregister(Group)


class AddressInline(TabularInline):
    model = Address
    fk_name = "user"
    extra = 0
    fields = ["label", "full_name", "phone", "house", "street", "city", "pincode", "is_default"]


@admin.register(Profile)
class ProfileAdmin(ModelAdmin):
    list_display = ["customer", "phone_icon", "order_count", "spent", "joined"]
    list_display_links = ["customer"]
    search_fields = ["phone", "user__first_name", "user__last_name", "user__email"]
    readonly_fields = ["user", "created_at", "addresses"]
    fields = ["user", "phone", "created_at", "addresses"]
    list_select_related = ["user"]

    def get_queryset(self, request):
        done = ~Q(user__orders__status="cancelled")
        return super().get_queryset(request).annotate(
            _orders=Count("user__orders", distinct=True),
            _spent=Sum("user__orders__total", filter=done))

    @display(description="Customer", ordering="user__first_name", header=True)
    def customer(self, obj):
        name = obj.user.get_full_name() or obj.user.username
        return [name, obj.user.email or "No email", initials(name)]

    @display(description="Mobile", ordering="phone")
    def phone_icon(self, obj):
        return icon_text("call", obj.phone, muted=True)

    @display(description="Spent", ordering="_spent")
    def spent(self, obj):
        return money(obj._spent or 0)

    @display(description="Joined", ordering="created_at")
    def joined(self, obj):
        return when(obj.created_at)

    @display(description="Name", ordering="user__first_name")
    def name(self, obj):
        return obj.user.get_full_name() or obj.user.username

    @display(description="Email")
    def email(self, obj):
        return obj.user.email or "—"

    @display(description="Orders", ordering="_orders")
    def order_count(self, obj):
        return icon_text("receipt_long", obj._orders, muted=True)

    @display(description="Saved addresses")
    def addresses(self, obj):
        return "\n".join(str(a) for a in obj.user.addresses.all()) or "—"


# ---------------------------------------------------------------- staff logins (owner only)
ROLES = [("helper", "Helper: orders, delivery schedule and stock"), ("owner", "Owner: everything"), ("none", "No admin access")]


def role_of(user):
    return "none" if not user.is_staff else "owner" if user.is_superuser else "helper"


class RoleForm(forms.ModelForm):
    role = forms.ChoiceField(label="Can use", choices=ROLES, widget=UnfoldAdminSelectWidget, initial="helper")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["role"].initial = role_of(self.instance)


class StaffCreationForm(RoleForm, UserCreationForm):
    usable_password = None  # staff always sign in with a password


class StaffChangeForm(RoleForm, UserChangeForm):
    pass


@admin.register(User)
class StaffAdmin(DjangoUserAdmin, ModelAdmin):
    """Logins for the admin panel. Customers have their own list, so they are left out of this one."""
    form, add_form, change_password_form = StaffChangeForm, StaffCreationForm, AdminPasswordChangeForm
    list_display = ["person", "role", "is_active", "signed_in"]
    list_display_links = ["person"]
    list_filter = []
    ordering = ["-is_superuser", "first_name", "username"]
    fieldsets = [(None, {"fields": ["username", "first_name", "last_name", "email", "role", "is_active", "password"]})]
    add_fieldsets = [(None, {"fields": ["username", "first_name", "role", "password1", "password2"],
                             "description": "The helper signs in at /admin/ with this username and password."})]

    def _owner(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser
    has_module_permission = has_view_permission = has_change_permission = has_delete_permission = _owner

    def has_add_permission(self, request):
        return self._owner(request)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        match = request.resolver_match
        return qs.filter(is_staff=True) if match and match.url_name == "auth_user_changelist" else qs

    def save_model(self, request, obj, form, change):
        role = form.cleaned_data.get("role")
        if change and obj.pk == request.user.pk and (role != "owner" or not obj.is_active):
            role, obj.is_active = "owner", True
            self.message_user(request, "You can't take away your own owner access. Ask another owner to do it.", messages.WARNING)
        if role:
            obj.is_staff, obj.is_superuser = role != "none", role == "owner"
        super().save_model(request, obj, form, change)
        if role:
            helpers, _ = Group.objects.get_or_create(name=HELPERS)
            (obj.groups.add if role == "helper" else obj.groups.remove)(helpers)

    @display(description="Name", ordering="first_name", header=True)
    def person(self, obj):
        return [obj.get_full_name() or obj.username, obj.username, initials(obj.get_full_name() or obj.username)]

    @display(description="Can use", label={"owner": "success", "helper": "info", "none": "default"})
    def role(self, obj):
        key = role_of(obj)
        return key, dict(ROLES)[key].split(":")[0]

    @display(description="Last signed in", ordering="last_login")
    def signed_in(self, obj):
        return when(obj.last_login) if obj.last_login else "Never"


@admin.register(Group)
class StaffGroupAdmin(DjangoGroupAdmin, ModelAdmin):
    """Not in the menu: only for fine-tuning what helpers may do (/admin/auth/group/)."""
