
import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from .models import NewsletterSubscriber


class NewsletterSubscriberModelTests(TestCase):

    def test_new_subscriber_starts_pending(self):
        subscriber = NewsletterSubscriber.objects.create(
            email="developer@example.com",
        )

        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.PENDING,
        )
        self.assertFalse(subscriber.is_verified)
        self.assertIsNone(subscriber.verified_at)
        self.assertIsNone(subscriber.unsubscribed_at)

    def test_subscriber_uses_uuid_primary_key(self):
        subscriber = NewsletterSubscriber.objects.create(
            email="uuid@example.com",
        )

        self.assertIsInstance(subscriber.pk, uuid.UUID)

    def test_email_normalization(self):
        subscriber = NewsletterSubscriber(
            email="  Developer@Example.COM  ",
        )

        subscriber.full_clean()
        subscriber.save()

        self.assertEqual(
            subscriber.email,
            "developer@example.com",
        )

    def test_email_normalization_on_direct_create(self):
        subscriber = NewsletterSubscriber.objects.create(
            email="  DIRECT@Example.COM  ",
        )

        self.assertEqual(
            subscriber.email,
            "direct@example.com",
        )

    def test_invalid_email_rejected(self):
        subscriber = NewsletterSubscriber(
            email="invalid-email",
        )

        with self.assertRaises(ValidationError):
            subscriber.full_clean()

    def test_duplicate_email_rejected(self):
        NewsletterSubscriber.objects.create(
            email="duplicate@example.com",
        )

        duplicate = NewsletterSubscriber(
            email="duplicate@example.com",
        )

        with self.assertRaises(ValidationError):
            duplicate.full_clean()

    def test_activate_subscriber(self):
        subscriber = NewsletterSubscriber.objects.create(
            email="activate@example.com",
        )

        original_token = subscriber.verification_token

        subscriber.activate()
        subscriber.refresh_from_db()

        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.ACTIVE,
        )
        self.assertTrue(subscriber.is_verified)
        self.assertIsNotNone(subscriber.verified_at)
        self.assertIsNone(subscriber.unsubscribed_at)

        self.assertNotEqual(
            subscriber.verification_token,
            original_token,
        )

    def test_unsubscribe_subscriber(self):
        subscriber = NewsletterSubscriber.objects.create(
            email="unsubscribe@example.com",
        )

        subscriber.activate()

        original_token = subscriber.unsubscribe_token

        subscriber.unsubscribe()
        subscriber.refresh_from_db()

        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.UNSUBSCRIBED,
        )
        self.assertFalse(subscriber.is_verified)
        self.assertIsNotNone(subscriber.unsubscribed_at)

        self.assertNotEqual(
            subscriber.unsubscribe_token,
            original_token,
        )

    def test_restart_verification(self):
        subscriber = NewsletterSubscriber.objects.create(
            email="restart@example.com",
        )

        subscriber.activate()
        subscriber.unsubscribe()

        previous_verification_token = (
            subscriber.verification_token
        )
        previous_unsubscribe_token = (
            subscriber.unsubscribe_token
        )

        subscriber.restart_verification()
        subscriber.refresh_from_db()

        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.PENDING,
        )
        self.assertFalse(subscriber.is_verified)
        self.assertIsNone(subscriber.verified_at)
        self.assertIsNone(subscriber.unsubscribed_at)

        self.assertNotEqual(
            subscriber.verification_token,
            previous_verification_token,
        )
        self.assertNotEqual(
            subscriber.unsubscribe_token,
            previous_unsubscribe_token,
        )

    def test_active_without_verified_timestamp_is_not_verified(self):
        subscriber = NewsletterSubscriber.objects.create(
            email="inconsistent@example.com",
            status=NewsletterSubscriber.Status.ACTIVE,
        )

        self.assertFalse(subscriber.is_verified)

    def test_string_representation(self):
        subscriber = NewsletterSubscriber.objects.create(
            email="display@example.com",
        )

        self.assertEqual(
            str(subscriber),
            "display@example.com",
        )


class NewsletterAdminTests(TestCase):

    def setUp(self):
        User = get_user_model()

        self.admin_user = User.objects.create_superuser(
            email="newsletter-admin@example.com",
            password="StrongTestPassword123!",
        )

        self.client.force_login(self.admin_user)

        self.subscriber = NewsletterSubscriber.objects.create(
            email="admin-test@example.com",
        )

    def test_admin_changelist_available(self):
        response = self.client.get(
            reverse(
                "admin:newsletter_newslettersubscriber_changelist"
            )
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "admin-test@example.com",
        )

    def test_admin_add_is_forbidden(self):
        response = self.client.get(
            reverse(
                "admin:newsletter_newslettersubscriber_add"
            )
        )

        self.assertIn(
            response.status_code,
            (302, 403),
        )

    def test_admin_detail_is_read_only(self):
        response = self.client.get(
            reverse(
                "admin:newsletter_newslettersubscriber_change",
                args=[self.subscriber.pk],
            )
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "admin-test@example.com",
        )

    def test_admin_cannot_modify_subscriber(self):
        change_url = reverse(
            "admin:newsletter_newslettersubscriber_change",
            args=[self.subscriber.pk],
        )

        response = self.client.post(
            change_url,
            {
                "email": "changed@example.com",
                "status": NewsletterSubscriber.Status.ACTIVE,
            },
        )

        self.assertIn(
            response.status_code,
            (200, 302, 403),
        )

        self.subscriber.refresh_from_db()

        self.assertEqual(
            self.subscriber.email,
            "admin-test@example.com",
        )

        self.assertEqual(
            self.subscriber.status,
            NewsletterSubscriber.Status.PENDING,
        )

    def test_admin_delete_is_forbidden(self):
        response = self.client.post(
            reverse(
                "admin:newsletter_newslettersubscriber_delete",
                args=[self.subscriber.pk],
            ),
            follow=False,
        )

        self.assertIn(
            response.status_code,
            (302, 403),
        )

        self.assertTrue(
            NewsletterSubscriber.objects.filter(
                pk=self.subscriber.pk
            ).exists()
        )
