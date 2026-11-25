
from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils.text import slugify

from .avatar_field import DeveloperAvatarField
from .avatar_storage import DeveloperAvatarStorage


class Skill(models.Model):
    name = models.CharField(
        max_length=80,
        unique=True,
    )

    slug = models.SlugField(
        max_length=100,
        unique=True,
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)

        super().save(*args, **kwargs)


from security.querysets import ProtectedUploadManager


class DeveloperProfile(models.Model):

    objects = ProtectedUploadManager()

    EXPERIENCE_CHOICES = [
        ("BEGINNER", "Beginner"),
        ("JUNIOR", "Junior Developer"),
        ("MID", "Mid-Level Developer"),
        ("SENIOR", "Senior Developer"),
        ("LEAD", "Tech Lead"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="developer_profile",
    )

    username = models.SlugField(
        max_length=100,
        unique=True,
        blank=True,
    )

    headline = models.CharField(
        max_length=160,
        blank=True,
    )

    bio = models.TextField(
        max_length=2000,
        blank=True,
    )

    location = models.CharField(
        max_length=120,
        blank=True,
    )

    avatar = DeveloperAvatarField(
        storage=DeveloperAvatarStorage(),
        upload_to="developer_avatars/",
        blank=True,
        null=True,
        validators=[
            FileExtensionValidator(
                allowed_extensions=[
                    "jpg",
                    "jpeg",
                    "png",
                    "webp",
                ],
            ),
        ],
    )

    experience_level = models.CharField(
        max_length=20,
        choices=EXPERIENCE_CHOICES,
        default="BEGINNER",
    )

    available_for_collaboration = models.BooleanField(
        default=True,
    )

    skills = models.ManyToManyField(
        Skill,
        blank=True,
        related_name="developers",
    )

    github_url = models.URLField(
        blank=True,
    )

    linkedin_url = models.URLField(
        blank=True,
    )

    portfolio_url = models.URLField(
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        base_manager_name = "objects"
        default_manager_name = "objects"
        ordering = ["-created_at"]

    def __str__(self):
        return self.username or self.user.email

    def save(self, *args, **kwargs):
        if not self.username:
            base = (
                slugify(
                    self.user.email.split("@")[0]
                )[:70]
                or "developer"
            )

            candidate = base
            number = 2

            while (
                DeveloperProfile.objects.filter(
                    username=candidate
                )
                .exclude(pk=self.pk)
                .exists()
            ):
                candidate = f"{base}-{number}"
                number += 1

            self.username = candidate

        super().save(*args, **kwargs)
