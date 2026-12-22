from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q

from .models import normalize_phone


class PhoneOrEmailBackend(ModelBackend):
    """Sign in with mobile number, email or username (staff) plus password."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        User = get_user_model()
        if username is None:
            username = kwargs.get(User.USERNAME_FIELD)
        if not username or not password:
            return None
        ident = username.strip()
        query = Q(username__iexact=ident) | Q(email__iexact=ident)
        phone = normalize_phone(ident)
        if phone:
            query |= Q(profile__phone=phone) | Q(username=phone)
        users = list(User.objects.filter(query).distinct()[:2])
        if len(users) != 1:
            User().set_password(password)  # spend similar time either way (timing attacks)
            return None
        user = users[0]
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
