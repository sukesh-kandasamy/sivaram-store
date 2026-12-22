import datetime as dt

from django import forms
from django.utils import timezone
from django.utils.translation import gettext as _, gettext_lazy

from .models import Order


class CheckoutForm(forms.Form):
    fulfilment = forms.ChoiceField(choices=Order.Fulfilment.choices, widget=forms.RadioSelect)
    address = forms.IntegerField(required=False)
    date = forms.DateField(input_formats=["%Y-%m-%d"])
    # a time chip, or the "other time" box (time_custom) when the chips don't suit
    time = forms.TimeField(required=False, input_formats=["%H:%M", "%H:%M:%S"],
                           error_messages={"invalid": gettext_lazy("Please enter a valid time.")})
    time_custom = forms.TimeField(required=False, input_formats=["%H:%M", "%H:%M:%S"],
                                  error_messages={"invalid": gettext_lazy("Please enter a valid time.")})
    payment = forms.ChoiceField(choices=[(Order.Payment.COD, gettext_lazy("Cash")), (Order.Payment.AT_STORE, gettext_lazy("Pay at shop"))])
    notes = forms.CharField(required=False, max_length=300)

    def __init__(self, *args, user, store, **kwargs):
        self.user, self.store = user, store
        super().__init__(*args, **kwargs)
        allowed = []
        if store.delivery_enabled:
            allowed.append(Order.Fulfilment.DELIVERY)
        if store.pickup_enabled:
            allowed.append(Order.Fulfilment.PICKUP)
        self.fields["fulfilment"].choices = [(c, Order.Fulfilment(c).label) for c in allowed]

    @property
    def time_mode_custom(self):
        return self.is_bound and self.data.get("time_mode") == "custom"

    def clean(self):
        data = super().clean()
        fulfilment = data.get("fulfilment")

        if fulfilment == Order.Fulfilment.DELIVERY:
            addr_id = data.get("address")
            address = self.user.addresses.filter(pk=addr_id).first() if addr_id else None
            if not address:
                self.add_error("address", _("Please choose a delivery address."))
            elif not self.store.delivers_to(address.pincode):
                self.add_error("address", _("Sorry, we don't deliver to %(pincode)s yet. Choose store pickup instead.")
                               % {"pincode": address.pincode})
            data["address_obj"] = address
            if data.get("payment") != Order.Payment.COD:
                data["payment"] = Order.Payment.COD
        elif fulfilment == Order.Fulfilment.PICKUP:
            data["payment"] = Order.Payment.AT_STORE

        day = data.get("date")
        time = data.get("time_custom") if self.data.get("time_mode") == "custom" else data.get("time")
        time = time or data.get("time") or data.get("time_custom")
        if day and not time and "time" not in self.errors and "time_custom" not in self.errors:
            self.add_error("time", _("Please choose a time."))
        if day and time:
            when = timezone.make_aware(dt.datetime.combine(day, time))
            error = self.store.validate_slot(when, fulfilment=fulfilment)
            if error:
                self.add_error("time", error)
            data["scheduled_for"] = when
        return data
