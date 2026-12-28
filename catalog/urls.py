from django.urls import path

from . import views

app_name = "catalog"

urlpatterns = [
    path("", views.home, name="home"),
    path("products/", views.product_list, name="products"),
    path("categories/", views.categories, name="categories"),
    path("category/<slug:slug>/", views.category_detail, name="category"),
    path("product/<slug:slug>/", views.product_detail, name="product"),
    path("policies/<slug:slug>/", views.policy, name="policy"),
    path("photo-credits/", views.credits, name="credits"),
    path("search/suggest/", views.suggest, name="suggest"),
    path("language/<str:code>/", views.set_language, name="set_language"),
]
