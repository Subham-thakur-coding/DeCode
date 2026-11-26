from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from datetime import timedelta

from media_security.models import MediaReservation
from media_security.policy import CHAT, COMMUNITY
from media_security.quotas import (
    MediaQuotaError,
    reserve_upload,
    mark_stored,
    mark_cleanup_required,
    release_after_confirmed_deletion,
    storage_usage,
)
from media_security.validators import validate_upload


class MediaQuotaTests(TestCase):

    def setUp(self):
        User = get_user_model()

        identity = {
            User.USERNAME_FIELD:
                "mediaquota@example.com",
        }

        if User.USERNAME_FIELD != "email":
            identity["email"] = (
                "mediaquota@example.com"
            )

        self.user = User.objects.create_user(
            password="Test-Only-Password-123!",
            **identity,
        )

        self.media = validate_upload(
            SimpleUploadedFile(
                "notes.txt",
                b"DeCode",
            ),
            CHAT,
        )

    def reserve(self):
        return reserve_upload(
            self.user, CHAT, self.media
        )

    def test_reservation_creation(self):
        item = self.reserve()

        self.assertEqual(
            item.state,
            MediaReservation.State.RESERVED,
        )

        self.assertEqual(
            item.size, self.media.size
        )

    def test_reserved_bytes_are_counted(self):
        self.reserve()

        self.assertEqual(
            storage_usage(), self.media.size
        )

    def test_user_usage(self):
        self.reserve()

        self.assertEqual(
            storage_usage(self.user),
            self.media.size,
        )

    def test_global_quota_rejection(self):
        with patch(
            "media_security.quotas.MAX_TOTAL_STORAGE_BYTES",
            self.media.size - 1,
        ):
            with self.assertRaises(MediaQuotaError):
                self.reserve()

    def test_exact_global_quota_allowed(self):
        with patch(
            "media_security.quotas.MAX_TOTAL_STORAGE_BYTES",
            self.media.size,
        ):
            self.reserve()

            with self.assertRaises(MediaQuotaError):
                self.reserve()

    def test_user_quota_rejection(self):
        with patch(
            "media_security.quotas.MAX_USER_STORAGE_BYTES",
            self.media.size - 1,
        ):
            with self.assertRaises(MediaQuotaError):
                self.reserve()

    def test_minute_rate_limit(self):
        with patch(
            "media_security.quotas.MAX_UPLOADS_PER_MINUTE",
            2,
        ):
            self.reserve()
            self.reserve()

            with self.assertRaises(MediaQuotaError):
                self.reserve()

    def test_daily_rate_limit(self):
        with patch(
            "media_security.quotas.MAX_UPLOADS_PER_DAY",
            2,
        ):
            self.reserve()
            self.reserve()

            with self.assertRaises(MediaQuotaError):
                self.reserve()

    def test_minute_limit_expires(self):
        item = self.reserve()

        MediaReservation.objects.filter(
            pk=item.pk
        ).update(
            created_at=(
                timezone.now()
                - timedelta(minutes=2)
            )
        )

        with patch(
            "media_security.quotas.MAX_UPLOADS_PER_MINUTE",
            1,
        ):
            self.reserve()

    def test_inactive_user_rejected(self):
        self.user.is_active = False

        with self.assertRaises(MediaQuotaError):
            self.reserve()

    def test_invalid_scope_rejected(self):
        with self.assertRaises(MediaQuotaError):
            reserve_upload(
                self.user,
                "INVALID",
                self.media,
            )

    def test_community_document_rejected(self):
        with self.assertRaises(MediaQuotaError):
            reserve_upload(
                self.user,
                COMMUNITY,
                self.media,
            )

    def test_unique_object_keys(self):
        first = self.reserve()
        second = self.reserve()

        self.assertNotEqual(
            first.object_key,
            second.object_key,
        )

    def test_mark_stored(self):
        item = self.reserve()
        result = mark_stored(item.pk)

        self.assertEqual(
            result.state,
            MediaReservation.State.STORED,
        )

    def test_stored_bytes_remain_counted(self):
        item = self.reserve()
        mark_stored(item.pk)

        self.assertEqual(
            storage_usage(), self.media.size
        )

    def test_cleanup_bytes_remain_counted(self):
        item = self.reserve()
        mark_stored(item.pk)
        mark_cleanup_required(item.pk)

        self.assertEqual(
            storage_usage(), self.media.size
        )

    def test_release_requires_cleanup_state(self):
        item = self.reserve()

        with self.assertRaises(MediaQuotaError):
            release_after_confirmed_deletion(
                item.pk
            )

    def test_release_restores_capacity(self):
        item = self.reserve()
        mark_stored(item.pk)
        mark_cleanup_required(item.pk)

        MediaReservation.objects.filter(
            pk=item.pk,
            state=MediaReservation.State.CLEANUP,
        ).update(
            state=MediaReservation.State.RELEASED,
        )

        self.assertEqual(storage_usage(), 0)

    def test_released_upload_counts_toward_rate(self):
        item = self.reserve()
        mark_stored(item.pk)
        mark_cleanup_required(item.pk)

        MediaReservation.objects.filter(
            pk=item.pk,
            state=MediaReservation.State.CLEANUP,
        ).update(
            state=MediaReservation.State.RELEASED,
        )

        with patch(
            "media_security.quotas.MAX_UPLOADS_PER_MINUTE",
            1,
        ):
            with self.assertRaises(MediaQuotaError):
                self.reserve()

    def test_released_media_cannot_be_stored(self):
        item = self.reserve()
        mark_stored(item.pk)
        mark_cleanup_required(item.pk)

        MediaReservation.objects.filter(
            pk=item.pk,
            state=MediaReservation.State.CLEANUP,
        ).update(
            state=MediaReservation.State.RELEASED,
        )

        with self.assertRaises(MediaQuotaError):
            mark_stored(item.pk)

    def test_release_is_idempotent(self):
        item = self.reserve()
        mark_stored(item.pk)
        mark_cleanup_required(item.pk)

        MediaReservation.objects.filter(
            pk=item.pk,
            state=MediaReservation.State.CLEANUP,
        ).update(
            state=MediaReservation.State.RELEASED,
        )

        MediaReservation.objects.filter(
            pk=item.pk,
            state=MediaReservation.State.CLEANUP,
        ).update(
            state=MediaReservation.State.RELEASED,
        )

        self.assertEqual(storage_usage(), 0)
