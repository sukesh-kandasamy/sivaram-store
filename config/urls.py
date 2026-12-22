from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from config import views as error_views

admin.site.site_header = settings.STORE_NAME
admin.site.site_title = settings.STORE_NAME

urlpatterns = [
    path("admin/", admin.site.urls),  # store management panel
    path("account/", include("accounts.urls")),
    path("", include("orders.urls")),
    path("", include("catalog.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    # While testing, DEBUG shows Django's yellow pages, so the shop's own error pages
    # can be previewed here.
    urlpatterns += [path("errors/<int:code>/", error_views.preview_error, name="preview_error")]

# Error pages used when DEBUG is off (templates/404.html, 403.html, 403_csrf.html, 500.html)
handler404 = "django.views.defaults.page_not_found"
handler403 = "django.views.defaults.permission_denied"
handler500 = "config.views.server_error"
