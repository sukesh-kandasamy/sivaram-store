"""Order alerts on customers' phones and computers, even when the store isn't open (Web Push).

The customer turns alerts on from the bell (static/js/store.js); their browser gives us a push
address, saved as a PushSubscription. When the shop moves an order along, Order.save calls
notify_event, and once the change is saved we send a short alert to each of that customer's
devices. The browser's background script (templates/sw.js) shows it, even with the store closed.
"""
import json
import logging
import threading

from django.conf import settings
from django.db import connection, transaction
from django.templatetags.static import static
from django.utils import translation
from django.utils.translation import gettext as _

log = logging.getLogger(__name__)


def enabled():
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def event_title(event):
    return _("Order #%(number)s · %(status)s") % {"number": event.order.number, "status": event.get_status_display()}


def notify_event(event):
    """Alert the customer's devices about this step, once the order change is saved."""
    if enabled():
        transaction.on_commit(lambda: _run_later(send_event, event.pk))


def _run_later(fn, *args):
    """Send in the background so the shop's Save button doesn't wait on push services.

    Vercel may freeze the app as soon as the page is sent, so there the alert goes out first."""
    if settings.ON_VERCEL:
        try:
            fn(*args)
        except Exception:
            log.exception("Push alert failed")
        return

    def run():
        try:
            fn(*args)
        except Exception:
            log.exception("Push alert failed")
        finally:
            connection.close()  # this thread's own database connection
    threading.Thread(target=run, daemon=True).start()


def send_event(event_pk):
    from .models import OrderEvent, PushSubscription
    event = OrderEvent.objects.select_related("order").filter(pk=event_pk).first()
    if not event or not event.order.user_id:
        return
    for sub in PushSubscription.objects.filter(user_id=event.order.user_id):
        with translation.override(sub.language):
            payload = {
                "title": event_title(event),
                "body": str(event.notice),
                "url": event.order.get_absolute_url(),
                "tag": f"order-{event.order.number}",
                "icon": static("img/icon-192.png"),
            }
        send(sub, payload)


def send(sub, payload):
    """Send one alert. A device that has turned alerts off (or was reset) is forgotten."""
    from pywebpush import WebPushException, webpush
    try:
        webpush(
            subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
            data=json.dumps(payload),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=24 * 60 * 60,  # an alert older than a day isn't worth showing
            timeout=10,
        )
        return True
    except WebPushException as exc:
        if getattr(exc.response, "status_code", None) in (404, 410):
            sub.delete()
        else:
            log.warning("Push alert to %s failed: %s", sub.endpoint[:60], exc)
    except Exception as exc:  # network trouble: the bell still shows the update
        log.warning("Push alert to %s failed: %s", sub.endpoint[:60], exc)
    return False
