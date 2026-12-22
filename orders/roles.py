"""Who sees what in the admin.

  Owner   a superuser: everything
  Helper  staff in the "Helpers" group: orders, delivery schedule and stock only

The group is created after `migrate` with the permissions below. Once it exists it is left alone.
The *_menu functions decide which menu items show (UNFOLD["SIDEBAR"] in config/settings.py)."""
HELPERS = "Helpers"
HELPER_PERMISSIONS = [("orders", "view_order"), ("orders", "change_order"), ("orders", "view_orderitem"),
                      ("catalog", "change_stock")]


def create_helpers_group(sender, **kwargs):
    from django.apps import apps
    from django.contrib.auth.management import create_permissions
    from django.contrib.auth.models import Group, Permission

    if Group.objects.filter(name=HELPERS).exists():
        return
    for label in ("catalog", "orders"):
        create_permissions(apps.get_app_config(label), verbosity=0)
    group = Group.objects.create(name=HELPERS)
    for app, codename in HELPER_PERMISSIONS:
        group.permissions.add(Permission.objects.get(content_type__app_label=app, codename=codename))


def can_see_sales(request):
    return request.user.has_perm("orders.view_sales")


def orders_menu(request):
    return request.user.has_perm("orders.view_order")


def stock_menu(request):
    from catalog.quick import can_change_stock
    return can_change_stock(request)


def products_menu(request):
    return request.user.has_perm("catalog.change_product")


def categories_menu(request):
    return request.user.has_perm("catalog.view_category")


def customers_menu(request):
    return request.user.has_perm("accounts.view_profile")


def settings_menu(request):
    return request.user.has_perm("orders.change_storesettings")


def owner_menu(request):
    return request.user.is_superuser
