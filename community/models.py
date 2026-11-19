
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator
from django.db import models
from django.utils import timezone


class CommunityPost(models.Model):
    class Status(models.TextChoices):
        PUBLISHED = "published", "Published"
        HIDDEN = "hidden", "Hidden"

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="community_posts",
    )

    content = models.TextField(
        max_length=5000,
        validators=[MaxLengthValidator(5000)],
    )

    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PUBLISHED,
        db_index=True,
    )

    created_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["status", "-created_at"],
                name="community_post_feed_idx",
            ),
        ]

    def __str__(self):
        return f"Post #{self.pk} by {self.author_id}"

    def clean(self):
        super().clean()

        if not self.content or not self.content.strip():
            raise ValidationError(
                {"content": "A post cannot be empty."}
            )

    def save(self, *args, **kwargs):
        self.content = (self.content or "").strip()
        self.full_clean()
        return super().save(*args, **kwargs)


class PostComment(models.Model):
    class Status(models.TextChoices):
        PUBLISHED = "published", "Published"
        HIDDEN = "hidden", "Hidden"

    post = models.ForeignKey(
        CommunityPost,
        on_delete=models.CASCADE,
        related_name="comments",
    )

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="community_comments",
    )

    content = models.TextField(
        max_length=2000,
        validators=[MaxLengthValidator(2000)],
    )

    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PUBLISHED,
        db_index=True,
    )

    created_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"Comment #{self.pk} on post #{self.post_id}"

    def clean(self):
        super().clean()

        if not self.content or not self.content.strip():
            raise ValidationError(
                {"content": "A comment cannot be empty."}
            )

    def save(self, *args, **kwargs):
        self.content = (self.content or "").strip()
        self.full_clean()
        return super().save(*args, **kwargs)


class PostLike(models.Model):
    post = models.ForeignKey(
        CommunityPost,
        on_delete=models.CASCADE,
        related_name="likes",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="community_likes",
    )

    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["post", "user"],
                name="community_unique_post_like",
            ),
        ]

    def __str__(self):
        return f"User #{self.user_id} likes post #{self.post_id}"
