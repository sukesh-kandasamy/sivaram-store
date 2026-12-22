from django.urls import path

from . import views

app_name = "orders"

urlpatterns = [
    path("cart/", views.cart_detail, name="cart"),
    path("cart/update/", views.cart_update, name="cart_update"),
    path("cart/clear/", views.cart_clear, name="cart_clear"),
    path("checkout/", views.checkout, name="checkout"),
    path("orders/", views.order_list, name="list"),
    path("notifications/", views.notifications, name="notifications"),
    path("notifications/push/", views.push_subscribe, name="push_subscribe"),
    path("notifications/push/off/", views.push_unsubscribe, name="push_unsubscribe"),
    path("sw.js", views.service_worker, name="service_worker"),
    path("manifest.webmanifest", views.web_manifest, name="manifest"),
    path("orders/<str:number>/", views.order_detail, name="detail"),
    path("orders/<str:number>/bill/", views.order_bill, name="bill"),
    path("orders/<str:number>/cancel/", views.order_cancel, name="cancel"),
    path("orders/<str:number>/reorder/", views.order_reorder, name="reorder"),
]
