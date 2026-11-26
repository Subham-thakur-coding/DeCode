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
        blank=True,
        default="",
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

        if self.content and self.content.strip():
            return

        # Internal creation service only. The temporary
        # permission is valid inside a database transaction
        # and must be removed before final validation.
        from django.db import transaction

        if (
            self._state.adding
            and getattr(
                self,
                "_creating_with_photos",
                False,
            ) is True
            and transaction.get_connection().in_atomic_block
        ):
            return

        if (
            self.pk
            and not self._state.adding
            and self.photos.exists()
        ):
            return

        raise ValidationError(
            {
                "content": (
                    "A post must contain text or photographs."
                )
            }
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
        blank=True,
        default="",
        max_length=2000,
        validators=[MaxLengthValidator(2000)],
    )

    gif_url = models.URLField(
        max_length=1000,
        blank=True,
        default="",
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

        from .gif_policy import validate_gif_url

        if self.gif_url:
            validate_gif_url(self.gif_url)

        if not self.content.strip() and not self.gif_url:

            raise ValidationError({
                "content": "Please write a comment or select a GIF."
            })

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


class PostPhoto(models.Model):
    """
    A sanitized Community photograph bound to a
    managed media reservation.

    Physical object deletion must be handled by
    the managed media lifecycle, not this model.
    """

    post = models.ForeignKey(
        CommunityPost,
        on_delete=models.PROTECT,
        related_name="photos",
    )

    reservation = models.OneToOneField(
        "media_security.MediaReservation",
        on_delete=models.PROTECT,
        related_name="community_photo",
    )

    position = models.PositiveSmallIntegerField()

    filename = models.CharField(max_length=150)

    content_type = models.CharField(
        max_length=100,
        default="image/webp",
        editable=False,
    )

    size = models.PositiveBigIntegerField()

    sha256 = models.CharField(max_length=64)

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["position", "pk"]

        constraints = [
            models.UniqueConstraint(
                fields=["post", "position"],
                name="community_unique_photo_position",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    position__gte=1,
                    position__lte=4,
                ),
                name="community_photo_position_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    size__gt=0,
                    size__lte=5000000,
                ),
                name="community_photo_size_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    content_type="image/webp",
                ),
                name="community_photo_webp_only",
            ),
        ]

    def __str__(self):
        return (
            f"Photo {self.position} "
            f"on post #{self.post_id}"
        )

    def clean(self):
        super().clean()

        import re

        from media_security.models import (
            MediaReservation,
        )

        errors = {}

        if not (
            type(self.position) is int
            and 1 <= self.position <= 4
        ):
            errors["position"] = (
                "Photo position must be between 1 and 4."
            )

        if not (
            type(self.size) is int
            and 0 < self.size <= 5000000
        ):
            errors["size"] = (
                "Invalid photograph size."
            )

        if self.content_type != "image/webp":
            errors["content_type"] = (
                "Only sanitized WebP photographs are allowed."
            )

        if not re.fullmatch(
            r"[a-f0-9]{64}",
            self.sha256 or "",
        ):
            errors["sha256"] = (
                "Invalid photograph SHA256 digest."
            )

        filename = self.filename or ""

        if (
            not re.fullmatch(
                r"[A-Za-z0-9._ -]{1,150}",
                filename,
            )
            or filename != filename.strip(" .")
            or not filename.lower().endswith(".webp")
        ):
            errors["filename"] = (
                "Invalid sanitized photograph filename."
            )

        if self.post_id and self.reservation_id:

            post = CommunityPost.objects.filter(
                pk=self.post_id,
            ).first()

            reservation = MediaReservation.objects.filter(
                pk=self.reservation_id,
            ).first()

            if post is None:
                errors["post"] = (
                    "The Community post does not exist."
                )

            if reservation is None:
                errors["reservation"] = (
                    "The media reservation does not exist."
                )

            else:

                if reservation.scope != (
                    MediaReservation.Scope.COMMUNITY
                ):
                    errors["reservation"] = (
                        "Community media reservation required."
                    )

                elif reservation.state != (
                    MediaReservation.State.STORED
                ):
                    errors["reservation"] = (
                        "The media reservation is not stored."
                    )

                elif (
                    post is not None
                    and reservation.owner_id != post.author_id
                ):
                    errors["reservation"] = (
                        "Media ownership does not match "
                        "the post author."
                    )

                elif reservation.size != self.size:
                    errors["size"] = (
                        "Photograph size does not match "
                        "its reservation."
                    )

                elif not re.fullmatch(
                    r"community/[a-f0-9]{32}\.webp",
                    reservation.object_key,
                ):
                    errors["reservation"] = (
                        "Invalid Community storage key."
                    )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class CommentLike(models.Model):

    comment = models.ForeignKey(
        PostComment,
        on_delete=models.CASCADE,
        related_name="likes",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="community_comment_likes",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:

        constraints = [
            models.UniqueConstraint(
                fields=["comment", "user"],
                name="community_unique_comment_like",
            ),
        ]

    def __str__(self):

        return f"Comment {self.comment_id} liked by {self.user_id}"


class GifRateCounter(models.Model):
    """Persistent fixed-window GIF provider request counter."""

    key = models.CharField(
        max_length=100,
        primary_key=True,
        editable=False,
    )

    window = models.PositiveBigIntegerField(
        default=0,
    )

    count = models.PositiveIntegerField(
        default=0,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        verbose_name = "GIF rate counter"
        verbose_name_plural = "GIF rate counters"

    def __str__(self):
        return self.key
