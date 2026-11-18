from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import DeveloperProfile


@receiver(
    post_save,
    sender=settings.AUTH_USER_MODEL,
    dispatch_uid="profiles_create_developer_profile",
)
def create_developer_profile(sender, instance, created, **kwargs):
    if created:
        DeveloperProfile.objects.get_or_create(user=instance)