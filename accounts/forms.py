from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, SetPasswordForm
from django.utils.translation import gettext as _, gettext_lazy

from .models import Address, Profile, normalize_phone

User = get_user_model()


class StyledFormMixin:
    """Give every widget the shared 'field' look and phone-friendly attributes."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            w = field.widget
            if isinstance(w, forms.RadioSelect):
                w.attrs.setdefault("class", "sr-only")
            elif isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "size-5 rounded accent-brand-600")
            else:
                w.attrs.setdefault("class", "field")


def clean_phone_value(value):
    phone = normalize_phone(value)
    if not phone or phone[0] not in "6789":
        raise forms.ValidationError(_("Enter a valid 10-digit mobile number."))
    return phone


PHONE_ATTRS = {"inputmode": "numeric", "autocomplete": "tel", "placeholder": gettext_lazy("10-digit mobile number"), "maxlength": "14"}


class SignupForm(StyledFormMixin, forms.Form):
    full_name = forms.CharField(label=gettext_lazy("Full name"), max_length=100,
                                widget=forms.TextInput(attrs={"autocomplete": "name", "placeholder": gettext_lazy("Your name")}))
    phone = forms.CharField(label=gettext_lazy("Mobile number"), widget=forms.TextInput(attrs=PHONE_ATTRS))
    email = forms.EmailField(label=gettext_lazy("Email (optional)"), required=False,
                             widget=forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "you@example.com"}))
    password1 = forms.CharField(label=gettext_lazy("Create password"), strip=False,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
                                help_text=gettext_lazy("At least 8 characters. Avoid common passwords."))
    password2 = forms.CharField(label=gettext_lazy("Confirm password"), strip=False,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean_phone(self):
        phone = clean_phone_value(self.cleaned_data["phone"])
        if Profile.objects.filter(phone=phone).exists() or User.objects.filter(username=phone).exists():
            raise forms.ValidationError(_("An account with this mobile number already exists. Please sign in."))
        return phone

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip().lower()
        if email and User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(_("An account with this email already exists."))
        return email

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", _("The two passwords don't match."))
        elif p1:
            user = User(username=data.get("phone", ""), first_name=data.get("full_name", ""), email=data.get("email", ""))
            try:
                password_validation.validate_password(p1, user)
            except forms.ValidationError as e:
                self.add_error("password1", e)
        return data

    def save(self):
        d = self.cleaned_data
        first, __, last = d["full_name"].strip().partition(" ")
        user = User.objects.create_user(username=d["phone"], email=d["email"], password=d["password1"],
                                        first_name=first, last_name=last)
        Profile.objects.create(user=user, phone=d["phone"])
        return user


class SigninForm(StyledFormMixin, AuthenticationForm):
    username = forms.CharField(label=gettext_lazy("Mobile number or email"),
                               widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username",
                                                             "placeholder": gettext_lazy("Mobile number or email")}))
    error_messages = {
        "invalid_login": gettext_lazy("That mobile number/email and password don't match. Please try again."),
        "inactive": gettext_lazy("This account is disabled. Please contact the shop."),
    }


class ProfileForm(StyledFormMixin, forms.Form):
    full_name = forms.CharField(label=gettext_lazy("Full name"), max_length=100, widget=forms.TextInput(attrs={"autocomplete": "name"}))
    phone = forms.CharField(label=gettext_lazy("Mobile number"), widget=forms.TextInput(attrs=PHONE_ATTRS),
                            help_text=gettext_lazy("You sign in with this number."))
    email = forms.EmailField(label=gettext_lazy("Email (optional)"), required=False,
                             widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    current_password = forms.CharField(
        label=gettext_lazy("Current password"), required=False, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        help_text=gettext_lazy("Needed only when you change your mobile number."))

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        profile = getattr(user, "profile", None)
        self.old_phone = profile.phone if profile else ""
        super().__init__(*args, **kwargs)
        if user is not None and not user.has_usable_password():
            del self.fields["current_password"]  # signed up with Google, so there is no password to check

    def clean_phone(self):
        phone = clean_phone_value(self.cleaned_data["phone"])
        if (Profile.objects.filter(phone=phone).exclude(user=self.user).exists()
                or User.objects.filter(username=phone).exclude(pk=self.user.pk).exists()):
            raise forms.ValidationError(_("Another account already uses this mobile number."))
        return phone

    @property
    def phone_changed(self):
        return bool(self.is_bound and self.cleaned_data.get("phone") and self.cleaned_data["phone"] != self.old_phone) \
            if hasattr(self, "cleaned_data") else False

    def clean(self):
        data = super().clean()
        if self.phone_changed and self.user.has_usable_password():
            if not data.get("current_password"):
                self.add_error("current_password", _("Enter your current password to change your mobile number."))
            elif not self.user.check_password(data["current_password"]):
                self.add_error("current_password", _("That password isn't right."))
        return data

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip().lower()
        if email and User.objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError(_("Another account already uses this email."))
        return email

    def save(self):
        first, __, last = self.cleaned_data["full_name"].strip().partition(" ")
        self.user.first_name, self.user.last_name = first, last
        self.user.email = self.cleaned_data["email"]
        phone = self.cleaned_data["phone"]
        fields = ["first_name", "last_name", "email"]
        if phone != self.old_phone and self.user.username in (self.old_phone, ""):
            self.user.username = phone  # customers' username is their number; keep them in step
            fields.append("username")
        self.user.save(update_fields=fields)
        Profile.objects.update_or_create(user=self.user, defaults={"phone": phone})


class StyledPasswordChangeForm(StyledFormMixin, PasswordChangeForm):
    # Same English as Django's own texts, marked here because Django ships no Tamil for them.
    error_messages = {
        **PasswordChangeForm.error_messages,
        "password_mismatch": gettext_lazy("The two password fields didn’t match."),
        "password_incorrect": gettext_lazy("Your old password was entered incorrectly. Please enter it again."),
    }

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        self.fields["old_password"].label = gettext_lazy("Old password")
        self.fields["new_password1"].label = gettext_lazy("New password")
        self.fields["new_password2"].label = gettext_lazy("New password confirmation")
        # the page's live check warns about passwords too close to the customer's own details
        profile = getattr(user, "profile", None)
        personal = [user.first_name, user.last_name, user.username, user.email, profile.phone if profile else ""]
        self.fields["new_password1"].widget.attrs["data-personal"] = "|".join(p for p in personal if p)


class StyledSetPasswordForm(StyledFormMixin, SetPasswordForm):
    """For customers who joined with Google: set a first password without an old one."""

    error_messages = {**SetPasswordForm.error_messages,
                      "password_mismatch": gettext_lazy("The two password fields didn’t match.")}

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        self.fields["new_password1"].label = gettext_lazy("New password")
        self.fields["new_password2"].label = gettext_lazy("New password confirmation")


class DeleteAccountForm(StyledFormMixin, forms.Form):
    """Asks for the password (when the account has one) before the account is erased."""

    password = forms.CharField(label=gettext_lazy("Your password"), strip=False,
                               widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        if not user.has_usable_password():
            del self.fields["password"]  # joined with Google: being signed in is the check

    def clean_password(self):
        pw = self.cleaned_data["password"]
        if not self.user.check_password(pw):
            raise forms.ValidationError(_("That password isn't right."))
        return pw


class GoogleFinishForm(StyledFormMixin, forms.Form):
    """After a first Google sign-in: the mobile number the shop needs for deliveries."""

    full_name = forms.CharField(label=gettext_lazy("Full name"), max_length=100,
                                widget=forms.TextInput(attrs={"autocomplete": "name"}))
    phone = forms.CharField(label=gettext_lazy("Mobile number"), widget=forms.TextInput(attrs={**PHONE_ATTRS, "autofocus": True}),
                            help_text=gettext_lazy("We call this number about your deliveries."))

    def clean_phone(self):
        phone = clean_phone_value(self.cleaned_data["phone"])
        if Profile.objects.filter(phone=phone).exists() or User.objects.filter(username=phone).exists():
            raise forms.ValidationError(_("An account with this mobile number already exists. "
                                          "Please sign in with your mobile number and password."))
        return phone

    def save(self, email):
        d = self.cleaned_data
        first, __, last = d["full_name"].strip().partition(" ")
        user = User.objects.create_user(username=d["phone"], email=email, password=None,
                                        first_name=first, last_name=last)  # no password: signs in with Google
        Profile.objects.create(user=user, phone=d["phone"])
        return user


class AddressForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Address
        fields = ["label", "full_name", "phone", "house", "street", "landmark", "city", "pincode", "is_default"]
        widgets = {
            "label": forms.RadioSelect,
            "full_name": forms.TextInput(attrs={"autocomplete": "name"}),
            "phone": forms.TextInput(attrs=PHONE_ATTRS),
            "house": forms.TextInput(attrs={"autocomplete": "address-line1", "placeholder": gettext_lazy("e.g. No. 12, Lakshmi Apartments")}),
            "street": forms.TextInput(attrs={"autocomplete": "address-line2", "placeholder": gettext_lazy("e.g. 2nd Cross, Gandhi Nagar")}),
            "landmark": forms.TextInput(attrs={"placeholder": gettext_lazy("e.g. Near the temple (optional)")}),
            "city": forms.TextInput(attrs={"autocomplete": "address-level2"}),
            "pincode": forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "postal-code", "maxlength": "6"}),
        }
        labels = {
            "label": gettext_lazy("Label"),
            "landmark": gettext_lazy("Landmark"),
            "city": gettext_lazy("City"),
            "pincode": gettext_lazy("Pincode"),
            "is_default": gettext_lazy("Make this my default address"),
        }

    def __init__(self, *args, store_settings=None, **kwargs):
        self.store_settings = store_settings
        super().__init__(*args, **kwargs)

    def clean_phone(self):
        return clean_phone_value(self.cleaned_data["phone"])

    def clean_pincode(self):
        pin = self.cleaned_data["pincode"].strip()
        if self.store_settings and not self.store_settings.delivers_to(pin):
            raise forms.ValidationError(_("Sorry, we don't deliver to this pincode yet. You can still choose store pickup."))
        return pin
