"""Error pages for the shop (wired up in config/urls.py).

404 and 403 use Django's own views, which render 404.html / 403.html with the full
site frame. The 500 page is rendered here with a tiny, safe context: when the server
has crashed, the database or a context processor may be the cause, so nothing that
could fail again is touched.
"""
from django.conf import settings
from django.http import HttpResponseServerError
from django.template import loader
from django.views.decorators.csrf import requires_csrf_token
from django.views.defaults import page_not_found, permission_denied


@requires_csrf_token
def server_error(request):
    try:
        html = loader.get_template("500.html").render(
            {"store_name": settings.STORE_NAME, "store_phone": settings.STORE_PHONE}
        )
    except Exception:  # last resort: never let the error page itself fail
        html = "<h1>Server Error (500)</h1><p>Please try again in a minute.</p>"
    return HttpResponseServerError(html)


def preview_error(request, code):
    """DEBUG only: see the error pages at /errors/404/, /errors/403/, /errors/500/."""
    if code == 403:
        return permission_denied(request, exception=None)
    if code == 500:
        return server_error(request)
    return page_not_found(request, exception=None)
