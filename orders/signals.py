def forget_push_device(sender, request, user, **kwargs):
    """Signing out stops order alerts on this device, so the next person using it doesn't get them."""
    endpoint = request.session.get("push_endpoint") if request is not None else None
    if endpoint and user is not None:
        from .models import PushSubscription
        PushSubscription.objects.filter(user=user, endpoint=endpoint).delete()
