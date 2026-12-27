from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from orders.models import StoreSettings

from .models import Address, Profile, normalize_phone

PW = "Fresh-Veg-2026!"


def make_customer(phone="9876543210", email="cust@example.test", name="Ravi Kumar"):
    first, _, last = name.partition(" ")
    user = User.objects.create_user(username=phone, email=email, password=PW, first_name=first, last_name=last)
    Profile.objects.create(user=user, phone=phone)
    return user


class PhoneTests(TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_phone("+91 98765 43210"), "9876543210")
        self.assertEqual(normalize_phone("098765-43210"), "9876543210")
        self.assertEqual(normalize_phone("12345"), "")


class SignupSigninTests(TestCase):
    def test_signup_creates_account_and_logs_in(self):
        r = self.client.post(reverse("accounts:signup"), {
            "full_name": "Meena S", "phone": "+91 91234 56789", "email": "", "password1": PW, "password2": PW})
        self.assertRedirects(r, reverse("accounts:home"))
        p = Profile.objects.get()
        self.assertEqual(p.phone, "9123456789")
        self.assertEqual(p.user.first_name, "Meena")
        self.assertEqual(self.client.get(reverse("accounts:home")).status_code, 200)

    def test_signup_rejects_duplicates_and_bad_input(self):
        make_customer()
        r = self.client.post(reverse("accounts:signup"), {
            "full_name": "X", "phone": "9876543210", "email": "cust@example.test", "password1": PW, "password2": "nope"})
        form = r.context["form"]
        self.assertIn("phone", form.errors)
        self.assertIn("email", form.errors)
        self.assertIn("password2", form.errors)
        r = self.client.post(reverse("accounts:signup"), {
            "full_name": "X", "phone": "12345", "password1": "short", "password2": "short"})
        self.assertIn("phone", r.context["form"].errors)
        self.assertIn("password1", r.context["form"].errors)

    def test_signin_with_phone_or_email(self):
        make_customer()
        for ident in ["9876543210", "+91 98765 43210", "CUST@example.test"]:
            r = self.client.post(reverse("accounts:login"), {"username": ident, "password": PW})
            self.assertRedirects(r, reverse("accounts:home"), msg_prefix=ident)
            self.client.post(reverse("accounts:logout"))
        r = self.client.post(reverse("accounts:login"), {"username": "9876543210", "password": "wrong"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "don&#x27;t match")

    def test_signup_redirects_to_next(self):
        r = self.client.post(reverse("accounts:signup") + "?next=/checkout/", {
            "full_name": "A B", "phone": "9000000001", "password1": PW, "password2": PW, "next": "/checkout/"})
        self.assertRedirects(r, "/checkout/", fetch_redirect_response=False)
        r = self.client.post(reverse("accounts:signup"), {
            "full_name": "A B", "phone": "9000000002", "password1": PW, "password2": PW, "next": "https://evil.test/"})
        self.assertRedirects(r, reverse("accounts:home"))

    def test_account_pages_need_login(self):
        for name in ["accounts:home", "accounts:addresses", "accounts:profile", "orders:list"]:
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302, name)
            self.assertIn(reverse("accounts:login"), r.url)


class AddressTests(TestCase):
    def setUp(self):
        self.user = make_customer()
        self.client.force_login(self.user)

    def data(self, **kw):
        d = {"label": "home", "full_name": "Ravi", "phone": "9876543210", "house": "12", "street": "Main Rd",
             "landmark": "", "city": "Chennai", "pincode": "600001"}
        d.update(kw)
        return d

    def test_add_edit_delete_and_default(self):
        self.client.post(reverse("accounts:address_add"), self.data())
        self.client.post(reverse("accounts:address_add"), self.data(label="work", is_default="on"))
        a1, a2 = Address.objects.order_by("pk")
        self.assertFalse(a1.is_default)
        self.assertTrue(a2.is_default)
        self.client.post(reverse("accounts:address_edit", args=[a1.pk]), self.data(house="99"))
        a1.refresh_from_db()
        self.assertEqual(a1.house, "99")
        self.client.post(reverse("accounts:address_delete", args=[a2.pk]))
        a1.refresh_from_db()
        self.assertTrue(a1.is_default)

    def test_pincode_outside_delivery_area(self):
        s = StoreSettings.get()
        s.serviceable_pincodes = "600001, 600002"
        s.save()
        r = self.client.post(reverse("accounts:address_add"), self.data(pincode="641001"))
        self.assertIn("pincode", r.context["form"].errors)

    def test_cannot_touch_other_users_address(self):
        other = make_customer("9000000009", "o@example.test")
        a = Address.objects.create(user=other, full_name="O", phone="9000000009", house="1", street="s",
                                   city="c", pincode="600001")
        self.assertEqual(self.client.get(reverse("accounts:address_edit", args=[a.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("accounts:address_delete", args=[a.pk])).status_code, 404)


class ProfileEditTests(TestCase):
    def setUp(self):
        self.user = make_customer()
        self.client.force_login(self.user)
        self.url = reverse("accounts:profile")

    def post(self, **kw):
        data = {"full_name": "Ravi Kumar", "phone": "9876543210", "email": "cust@example.test", "current_password": ""}
        data.update(kw)
        return self.client.post(self.url, data)

    def test_page_shows_mobile_number(self):
        r = self.client.get(self.url)
        self.assertContains(r, 'name="phone"')
        self.assertContains(r, 'value="9876543210"')

    def test_name_change_needs_no_password(self):
        self.assertRedirects(self.post(full_name="Ravi K"), reverse("accounts:home"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Ravi")

    def test_new_number_needs_correct_password(self):
        r = self.post(phone="9123456789")
        self.assertContains(r, "Enter your current password")
        r = self.post(phone="9123456789", current_password="wrong-one")
        self.assertContains(r, "isn&#x27;t right")
        self.assertEqual(Profile.objects.get(user=self.user).phone, "9876543210")

    def test_change_number_and_sign_in_with_it(self):
        r = self.post(phone="+91 91234 56789", current_password=PW)
        self.assertRedirects(r, reverse("accounts:home"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.profile.phone, "9123456789")
        self.assertEqual(self.user.username, "9123456789")
        self.client.logout()
        self.assertTrue(self.client.login(username="9123456789", password=PW))
        self.client.logout()
        self.assertFalse(self.client.login(username="9876543210", password=PW))  # old number no longer works

    def test_number_already_used(self):
        make_customer(phone="9000011111", email="other@example.test")
        r = self.post(phone="9000011111", current_password=PW)
        self.assertContains(r, "Another account already uses this mobile number")
        self.assertContains(self.post(phone="12345"), "valid 10-digit mobile number")


class AccountHomeTests(TestCase):
    def test_long_email_shown_in_full_on_its_own_line(self):
        user = make_customer(email="sukesh.kandasamy.longname@gmail.com")
        self.client.force_login(user)
        r = self.client.get(reverse("accounts:home"))
        self.assertContains(r, "sukesh.kandasamy.longname<wbr>@gmail.com")  # wraps at the @ on phones
        self.assertContains(r, "+91 9876543210")

    def test_no_email(self):
        user = make_customer(email="")
        self.client.force_login(user)
        self.assertNotContains(self.client.get(reverse("accounts:home")), "<wbr>")


class AdminSignInPageTests(TestCase):
    def setUp(self):
        self.url = reverse("admin:login")
        User.objects.create_user("owner-test", password=PW, is_staff=True, is_superuser=True)

    def test_page_and_wrong_password(self):
        r = self.client.get(self.url)
        self.assertContains(r, "Sign in")
        self.assertContains(r, 'autocomplete="current-password"')
        r = self.client.post(self.url, {"username": "owner-test", "password": "wrong"})
        self.assertContains(r, "That username and password don't match")
        self.assertContains(r, 'value="owner-test"')  # the username stays filled in

    def test_empty_form(self):
        self.assertContains(self.client.post(self.url, {}), "Please type both your username and password.")

    def test_sign_in_goes_to_next_page(self):
        r = self.client.post(f"{self.url}?next=/admin/catalog/product/", {"username": "owner-test", "password": PW,
                                                                          "next": "/admin/catalog/product/"})
        self.assertRedirects(r, "/admin/catalog/product/", fetch_redirect_response=False)


from unittest import mock

from django.test import override_settings

GOOGLE = "accounts.views._verify_google_token"


@override_settings(GOOGLE_CLIENT_ID="test-client.apps.googleusercontent.com")
class GoogleSigninTests(TestCase):
    def setUp(self):
        StoreSettings.get()

    def post(self, claims, **extra):
        with mock.patch(GOOGLE, return_value=claims):
            return self.client.post(reverse("accounts:google"), {"credential": "tok", **extra})

    def test_button_shown_only_when_configured(self):
        self.assertContains(self.client.get(reverse("accounts:login")), 'id="google-button"')
        self.assertContains(self.client.get(reverse("accounts:signup")), 'id="google-button"')
        with self.settings(GOOGLE_CLIENT_ID=""):
            self.assertNotContains(self.client.get(reverse("accounts:login")), 'id="google-button"')

    def test_bad_token_rejected(self):
        res = self.post(None)
        self.assertEqual(res.status_code, 400)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_existing_customer_signed_in_by_email(self):
        user = make_customer(email="ravi@gmail.com")
        res = self.post({"email": "Ravi@Gmail.com", "email_verified": True, "name": "Ravi"}, next="/cart/")
        self.assertEqual(res.json(), {"redirect": "/cart/"})
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_sends_the_browser_to_a_real_address(self):
        # The page's script goes straight to this value, so it must be an address, not a view name
        make_customer(email="ravi@gmail.com")
        for extra in ({}, {"next": ""}, {"next": "https://evil.example/"}):
            res = self.post({"email": "ravi@gmail.com", "email_verified": True}, **extra)
            self.assertEqual(res.json(), {"redirect": "/account/"})

    def test_staff_cannot_use_google(self):
        User.objects.create_user("boss", email="boss@gmail.com", password=PW, is_staff=True)
        res = self.post({"email": "boss@gmail.com", "email_verified": True})
        self.assertEqual(res.status_code, 403)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_new_customer_gives_mobile_then_gets_account(self):
        res = self.post({"email": "new@gmail.com", "email_verified": True, "name": "Meena Devi"})
        self.assertEqual(res.json(), {"redirect": reverse("accounts:google_finish")})
        page = self.client.get(reverse("accounts:google_finish"))
        self.assertContains(page, "new@gmail.com")
        self.assertContains(page, "Meena Devi")
        res = self.client.post(reverse("accounts:google_finish"), {"full_name": "Meena Devi", "phone": "98400 12345"})
        self.assertRedirects(res, reverse("accounts:home"), fetch_redirect_response=False)
        user = User.objects.get(email="new@gmail.com")
        self.assertEqual((user.username, user.profile.phone, user.first_name), ("9840012345", "9840012345", "Meena"))
        self.assertFalse(user.has_usable_password())
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_finish_refuses_a_number_already_in_use(self):
        make_customer(phone="9840012345", email="")
        self.post({"email": "new@gmail.com", "email_verified": True, "name": "Meena"})
        res = self.client.post(reverse("accounts:google_finish"), {"full_name": "Meena", "phone": "9840012345"})
        self.assertContains(res, "already exists")
        self.assertFalse(User.objects.filter(email="new@gmail.com").exists())

    def test_finish_page_needs_a_google_sign_in_first(self):
        self.assertRedirects(self.client.get(reverse("accounts:google_finish")), reverse("accounts:login"),
                             fetch_redirect_response=False)

    def test_google_customer_sets_first_password_and_changes_number_without_one(self):
        self.post({"email": "new@gmail.com", "email_verified": True, "name": "Meena"})
        self.client.post(reverse("accounts:google_finish"), {"full_name": "Meena", "phone": "9840012345"})
        page = self.client.get(reverse("accounts:password"))
        self.assertNotContains(page, 'name="old_password"')
        res = self.client.post(reverse("accounts:profile"), {"full_name": "Meena", "phone": "9840099999",
                                                             "email": "new@gmail.com"})
        self.assertRedirects(res, reverse("accounts:home"), fetch_redirect_response=False)
        self.assertEqual(User.objects.get(email="new@gmail.com").profile.phone, "9840099999")
        res = self.client.post(reverse("accounts:password"), {"new_password1": "Kitchen-Mango-77", "new_password2": "Kitchen-Mango-77"})
        self.assertRedirects(res, reverse("accounts:home"), fetch_redirect_response=False)
        self.assertTrue(User.objects.get(email="new@gmail.com").check_password("Kitchen-Mango-77"))


class DeleteAccountTests(TestCase):
    def setUp(self):
        StoreSettings.get()
        self.user = make_customer()
        Address.objects.create(user=self.user, full_name="Ravi", phone="9876543210", house="1", street="Main St",
                               city="Salem", pincode="636001")
        self.client.login(username="9876543210", password=PW)

    def make_order(self, status):
        from decimal import Decimal
        from django.utils import timezone
        from orders.models import Order
        return Order.objects.create(user=self.user, status=status, fulfilment="pickup", customer_name="Ravi",
                                    customer_phone="9876543210", payment_method="cod",
                                    subtotal=Decimal("100"), total=Decimal("100"), scheduled_for=timezone.now())

    def test_link_on_account_page(self):
        self.assertContains(self.client.get(reverse("accounts:home")), reverse("accounts:delete"))

    def test_wrong_password_keeps_account(self):
        res = self.client.post(reverse("accounts:delete"), {"password": "nope"})
        self.assertContains(res, "isn&#x27;t right")
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_deletes_account_addresses_and_finished_orders(self):
        from orders.models import Order
        self.make_order("delivered"); self.make_order("cancelled")
        res = self.client.post(reverse("accounts:delete"), {"password": PW})
        self.assertRedirects(res, reverse("catalog:home"), fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertFalse(Profile.objects.filter(phone="9876543210").exists())
        self.assertFalse(Address.objects.exists())
        self.assertFalse(Order.objects.exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_blocked_while_an_order_is_in_progress(self):
        order = self.make_order("out_for_delivery")
        page = self.client.get(reverse("accounts:delete"))
        self.assertContains(page, "order in progress")
        self.assertContains(page, order.number)
        self.client.post(reverse("accounts:delete"), {"password": PW})
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_google_customer_needs_no_password(self):
        self.user.set_unusable_password(); self.user.save()
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse("accounts:delete")), 'name="password"')
        self.client.post(reverse("accounts:delete"))
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())

    def test_staff_cannot_delete_themselves(self):
        staff = User.objects.create_user("boss", password=PW, is_staff=True)
        self.client.force_login(staff)
        self.client.post(reverse("accounts:delete"), {"password": PW})
        self.assertTrue(User.objects.filter(pk=staff.pk).exists())
