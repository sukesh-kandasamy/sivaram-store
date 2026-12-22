from django.conf import settings
from django.utils import translation
from django.utils.cache import patch_vary_headers


class ShopLanguageMiddleware:
    """English unless the customer picked Tamil with the header switch (saved in a cookie).

    Unlike Django's LocaleMiddleware this ignores the browser's language, so English stays the
    default, and the admin panel (/admin/) is always English.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        code = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME, "")
        if code not in dict(settings.LANGUAGES) or request.path.startswith("/admin/"):
            code = settings.LANGUAGE_CODE
        translation.activate(code)
        request.LANGUAGE_CODE = code
        response = self.get_response(request)
        response.headers.setdefault("Content-Language", code)
        patch_vary_headers(response, ["Cookie"])
        translation.deactivate()
        return response


class ShopNotFoundMiddleware:
    """While testing (DEBUG on), show the shop's own 404 page instead of Django's yellow one.

    With DEBUG off, Django already uses templates/404.html, so this does nothing there.
    Add ?debug404 to the address to see Django's page with the list of URL patterns.
    Must be the last entry in MIDDLEWARE, so the session, language and signed-in user are ready.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (
            settings.DEBUG
            and response.status_code == 404
            and "debug404" not in request.GET
            and response.get("Content-Type", "").startswith("text/html")
            and b"DEBUG = True" in response.content  # Django's debug page, not a page a view built itself
        ):
            from django.views.defaults import page_not_found
            return page_not_found(request, exception=None)
        return response
