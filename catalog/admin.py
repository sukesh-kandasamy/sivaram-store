from django.contrib import admin, messages
from django.shortcuts import redirect
from django.urls import path, reverse
from django.db.models import Count, Q
from django.utils.html import format_html
from unfold.admin import ModelAdmin
from unfold.contrib.filters.admin import RangeNumericFilter
from unfold.decorators import action, display

from .admin_ui import icon_text, money
from .models import Category, Product
from .quick import prices_view, stock_save_view, stock_view


def thumb(image, size=48):
    if not image:
        return "—"
    return format_html('<img src="{}" style="width:{}px;height:{}px;object-fit:cover;border-radius:6px">',
                       image.url, size, size)


@admin.register(Category)
class CategoryAdmin(ModelAdmin):
    list_display = ["category_header", "product_count", "display_order", "is_active"]
    list_display_links = ["category_header"]
    list_editable = ["display_order", "is_active"]
    search_fields = ["name", "name_ta"]
    prepopulated_fields = {"slug": ["name"]}
    fieldsets = [
        ("Category", {"fields": ["name", "slug", "description", "icon", "image", "display_order", "is_active"]}),
        ("தமிழ் (Tamil)", {"fields": ["name_ta", "description_ta"],
                           "description": "Shown when a customer switches the shop to Tamil."}),
    ]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_products=Count("products"))

    @display(description="Category", ordering="name", header=True)
    def category_header(self, obj):
        pic = {"path": obj.image.url, "squared": True, "width": 44, "height": 44} if obj.image else None
        return [obj.name, obj.description[:60], obj.icon or obj.name[:1], pic]

    @display(description="Products", ordering="_products")
    def product_count(self, obj):
        return icon_text("inventory_2", obj._products, muted=True)


class StockFilter(admin.SimpleListFilter):
    title = "stock"
    parameter_name = "stock_status"

    def lookups(self, request, model_admin):
        return [("in", "In stock"), ("low", "Low stock (5 or less)"), ("out", "Out of stock")]

    def queryset(self, request, queryset):
        if self.value() == "in":
            return queryset.filter(is_available=True, stock__gt=0)
        if self.value() == "low":
            return queryset.filter(stock__gt=0, stock__lte=5)
        if self.value() == "out":
            return queryset.exclude(is_available=True, stock__gt=0)
        return queryset


@admin.register(Product)
class ProductAdmin(ModelAdmin):
    list_display = ["product_header", "category_icon", "price", "stock", "stock_badge", "is_available", "is_active"]
    list_display_links = ["product_header"]
    list_editable = ["price", "stock", "is_available", "is_active"]
    list_filter = ["category", StockFilter, "is_active", "is_featured", ("price", RangeNumericFilter)]
    list_filter_submit = True
    search_fields = ["name", "name_ta", "brand", "description"]
    list_select_related = ["category"]
    list_per_page = 50
    readonly_fields = ["created_at", "updated_at"]
    actions_row = actions_detail = ["add_size", "copy_product"]
    autocomplete_fields = ["pack_of"]
    SHARED = ["name", "name_ta", "category", "brand", "description", "description_ta", "gst_rate", "hsn_code"]  # same for all sizes
    change_form_before_template = "admin/catalog/copy_note.html"
    actions = ["mark_in_stock", "mark_out_of_stock", "show_on_site", "hide_from_site"]
    MORE = ["name_ta", "brand", "description", "description_ta", "mrp", ("gst_rate", "hsn_code"), "pack_of", "is_featured"]

    def get_fieldsets(self, request, obj=None):
        """Short form first; everything that is rarely needed is under More options."""
        more = ("More options", {"fields": self.MORE if obj is None else [*self.MORE, "slug", "created_at", "updated_at"],
                                 "classes": ["collapse"],
                                 "description": "Tamil name, MRP, GST and more. Packed goods usually need a GST % and HSN code; "
                                                "fresh vegetables and fruits are 0%."})
        return [
            (None, {"fields": ["image", "name", "category", "price",
                               ("unit_size", "unit"), "stock", "is_available", "is_active"]}),
            more,
        ]

    def get_form(self, request, obj=None, change=False, **kwargs):
        kwargs["help_texts"] = {"is_available": "Switch off to show it as “Out of stock”, even when some is left.",
                                "is_active": "Switch off to hide it from customers.", **(kwargs.get("help_texts") or {})}
        kwargs["labels"] = {"image": "Photo", "stock": "Stock (how many you have)", **(kwargs.get("labels") or {})}
        return super().get_form(request, obj, change=change, **kwargs)

    def get_urls(self):
        view = self.admin_site.admin_view
        return [
            path("stock/", view(lambda request: stock_view(self, request)), name="catalog_product_stock"),
            path("stock/save/", view(lambda request: stock_save_view(self, request)), name="catalog_product_stock_save"),
            path("prices/", view(lambda request: prices_view(self, request)), name="catalog_product_prices"),
        ] + super().get_urls()

    # ---------- Copy a product: opens the Add form filled in; nothing is saved until Save is pressed ----------
    COPY = ["name", "name_ta", "category", "brand", "description", "description_ta", "unit_size", "unit", "price", "mrp",
            "gst_rate", "hsn_code"]

    @action(description="Copy", icon="content_copy", permissions=["copy"])
    def copy_product(self, request, object_id):
        return redirect(f"{reverse('admin:catalog_product_add')}?copy={object_id}")

    @action(description="Add a size", icon="library_add", permissions=["copy"])
    def add_size(self, request, object_id):
        return redirect(f"{reverse('admin:catalog_product_add')}?copy={object_id}&size=1")

    def has_copy_permission(self, request, object_id=None):  # the theme also passes the product's id
        return self.has_add_permission(request)

    def _copy_source(self, request):
        pk = request.GET.get("copy", "")
        return Product.objects.filter(pk=pk).first() if pk.isdigit() else None

    def get_changeform_initial_data(self, request):
        source = self._copy_source(request)
        if not source:
            return super().get_changeform_initial_data(request)
        data = {**{f: getattr(source, f if f != "category" else "category_id") for f in self.COPY}, "stock": 0, "is_active": False}
        if "size" in request.GET:
            data.update(pack_of=source.item_id, unit_size=None, price=None, mrp=None, is_active=True)
        return data

    def add_view(self, request, form_url="", extra_context=None):
        source = self._copy_source(request)
        new_size = source and "size" in request.GET
        title = ({"title": f"Another size of {source.name}", "size_of": source} if new_size else
                 {"title": f"Copy of {source.name}", "copy_of": source} if source else {"title": "Add product"})
        return super().add_view(request, form_url, {**title, **(extra_context or {})})

    def save_model(self, request, obj, form, change):
        source = None if change else self._copy_source(request)
        if source and not obj.image and source.image:
            obj.image = source.image.name  # the same photo file, unless another was chosen
        old_photo = Product.objects.get(pk=obj.pk).image.name if change and "image" in form.changed_data else ""
        super().save_model(request, obj, form, change)
        if old_photo and obj.image:  # new photo: sizes that showed the same old photo get the new one too
            n = (Product.objects.filter(Q(pk=obj.item_id) | Q(pack_of=obj.item_id), image=old_photo).exclude(pk=obj.pk)
                 .update(image=obj.image.name))
            if n:
                self.message_user(request, f"The photo of the {n} other size{'' if n == 1 else 's'} of {obj.name} changed too.",
                                  messages.INFO)
        shared = [f for f in self.SHARED if change and f in form.changed_data]
        if shared:  # keep the other sizes the same
            n = (Product.objects.filter(Q(pk=obj.item_id) | Q(pack_of=obj.item_id)).exclude(pk=obj.pk)
                 .update(**{f: getattr(obj, f) for f in shared}))
            if n:
                self.message_user(request, f"The {n} other size{'' if n == 1 else 's'} of {obj.name} changed too.", messages.INFO)
        if source and not obj.is_active:
            self.message_user(request, f"{obj.name} is hidden from the shop. Turn on “Show on website” when it's ready.",
                              messages.WARNING)

    @display(description="Product", ordering="name", header=True)
    def product_header(self, obj):
        sub = " · ".join(x for x in [obj.unit_label, obj.brand, "★ Featured" if obj.is_featured else ""] if x)
        pic = {"path": obj.image.url, "squared": True, "width": 44, "height": 44} if obj.image else None
        return [obj.name, sub, obj.name[:1].upper(), pic]

    @display(description="Category", ordering="category__name")
    def category_icon(self, obj):
        return icon_text("category", obj.category.name, muted=True)

    @display(description="Stock level", label={"ok": "success", "low": "warning", "out": "danger"})
    def stock_badge(self, obj):
        if not obj.in_stock:
            return "out", "Out of stock"
        if obj.stock <= 5:
            return "low", "Low"
        return "ok", "In stock"

    @display(description="Unit")
    def unit_label(self, obj):
        return obj.unit_label

    @action(description="Mark selected as in stock")
    def mark_in_stock(self, request, queryset):
        n = queryset.update(is_available=True)
        self.message_user(request, f"{n} product(s) marked in stock.", messages.SUCCESS)

    @action(description="Mark selected as out of stock")
    def mark_out_of_stock(self, request, queryset):
        n = queryset.update(is_available=False)
        self.message_user(request, f"{n} product(s) marked out of stock.", messages.SUCCESS)

    @action(description="Show selected on website")
    def show_on_site(self, request, queryset):
        n = queryset.update(is_active=True)
        self.message_user(request, f"{n} product(s) shown on the website.", messages.SUCCESS)

    @action(description="Hide selected from website")
    def hide_from_site(self, request, queryset):
        n = queryset.update(is_active=False)
        self.message_user(request, f"{n} product(s) hidden from the website.", messages.SUCCESS)
