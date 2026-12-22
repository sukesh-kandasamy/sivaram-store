from django.apps import AppConfig


class OrdersConfig(AppConfig):
    name = 'orders'

    def ready(self):
        from django.db.models.signals import post_migrate

        from .roles import create_helpers_group
        post_migrate.connect(create_helpers_group, sender=self)

        from django.contrib.auth.signals import user_logged_out

        from .signals import forget_push_device
        user_logged_out.connect(forget_push_device)
