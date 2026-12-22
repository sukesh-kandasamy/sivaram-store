from django.apps import AppConfig


class OrdersConfig(AppConfig):
    name = 'orders'

    def ready(self):
        from django.db.models.signals import post_migrate

        from .roles import create_helpers_group
        post_migrate.connect(create_helpers_group, sender=self)
