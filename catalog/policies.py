"""The shop's policy pages (/policies/...), shown by views.policy.

These are promises to customers: change the words only when the shop agrees, change UPDATED too, and
then update the Tamil (python manage.py translations). A line starting with "- " is a bullet point.
%(...)s values come from Store settings, so the charges and hours are always the current ones."""
import datetime as dt

from django.utils.translation import gettext_lazy as _

UPDATED = dt.date(2026, 12, 27)

# address: (icon, title, summary, [(heading, [lines])])
POLICIES = {
    "privacy": ("shield", _("Privacy policy"), _("What we keep about you, why, and how to remove it."), [
        (_("What we collect"), [
            _("- Your name, mobile number and, if you give it, your email."),
            _("- Delivery addresses you save, with the receiver's name and mobile number."),
            _("- Your orders: items, prices, time, notes to the shop and whether they are paid."),
            _("- If you use Google sign-in: your name and email from Google. We never see your Google password."),
            _("- If you turn on order alerts: an alert address for that phone or computer."),
            _("Your password is stored in scrambled form, so nobody at the shop can read it."),
        ]),
        (_("How we use it"), [
            _("Only to run your account, prepare and deliver your orders, make bills, and call or message you about an order. We don't sell your details or use them for advertising."),
        ]),
        (_("Who else handles it"), [
            _("- The companies that host this website and its database. They store it for us, on servers that may be outside India."),
            _("- Google, if you use Google sign-in or view the map on our home page."),
            _("- Your browser's alert service, if you turn on order alerts."),
            _("We also share details when the law requires it."),
        ]),
        (_("Cookies"), [
            _("We use only the cookies the shop needs: to keep you signed in, remember your cart and language, and protect forms. There are no advertising or tracking cookies of ours."),
        ]),
        (_("Your choices"), [
            _("- See and correct your details any time in My account."),
            _("- Delete your account in My account, once you have no open orders. This erases your login, addresses and order history. We may keep bills that tax law requires."),
            _("- Turn off order alerts from the bell, or by signing out."),
        ]),
    ]),
    "terms": ("receipt", _("Terms of use"), _("The simple rules for ordering from us."), [
        (_("Your account"), [
            _("Give a correct name, mobile number and address, and keep your password to yourself. If you are under 18, please order with a parent or guardian."),
        ]),
        (_("Orders"), [
            _("An order is accepted when the shop confirms it. We may cancel an order if an item is out of stock, the address is too far, or we can't reach you. You pay nothing for a cancelled order."),
        ]),
        (_("Prices and payment"), [
            _("Prices are in rupees and include GST where it applies. Prices can change, but an order you have placed keeps its price."),
            _("You pay when you receive your order, at your door or at the shop."),
        ]),
        (_("Product photos"), [
            _("Photos are for guidance. The real pack, colour or size may look a little different."),
        ]),
        (_("The law that applies"), [
            _("Indian law applies to these terms. Nothing here takes away your rights as a consumer."),
        ]),
    ]),
    "refunds": ("bag", _("Cancellation and refunds"), _("How to cancel, and what we do if something is wrong."), [
        (_("Cancelling an order"), [
            _("You can cancel free of charge from My orders until the shop packs your order. After that, please call us."),
        ]),
        (_("Damaged, expired, wrong or missing items"), [
            _("Tell us within 24 hours of receiving your order. Keep the item and its pack so we can check it. Please check vegetables, fruits and other fresh items when you receive them."),
            _("You choose: a replacement, or your money back."),
        ]),
        (_("When you get your money"), [
            _("We pay an agreed refund on the same day, in cash or by UPI."),
            _("If you have already paid for an order that is cancelled, we return the full amount the same way."),
        ]),
    ]),
    "delivery": ("truck", _("Delivery and pickup"), _("Where we deliver, what it costs, and when."), [
        (_("Where we deliver"), [
            _("We deliver within about 5 km of the shop. If your address is too far, we'll call you or cancel the order at no cost."),
        ]),
        (_("Charges"), [
            _("- Delivery charge: %(charge)s"),
            _("- Free delivery from: %(free)s"),
            _("- Minimum order: %(minimum)s"),
            _("- Pickup from the shop is free."),
        ]),
        (_("Timing"), [
            _("Choose a time between %(opens)s and %(closes)s when you order. We aim to arrive at that time; rain, traffic or a busy day can cause a delay, and we'll call you if so."),
        ]),
        (_("When we arrive"), [
            _("Please have someone at home to receive and pay for the order. If nobody is there and we can't reach you by phone, we may cancel it."),
        ]),
    ]),
}
