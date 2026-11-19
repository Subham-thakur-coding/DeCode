
import uuid
from unittest.mock import patch

from django.test import (
    Client,
    TestCase,
    override_settings,
)
from django.urls import reverse

from .models import (
    NewsletterEmailOutbox,
    NewsletterSubscriber,
)


@override_settings(DEBUG=True)
class NewsletterViewTests(TestCase):

    def setUp(self):
        self.subscribe_url = reverse(
            "newsletter:subscribe"
        )

    def create_subscriber(
        self,
        email="developer@example.com",
    ):
        return NewsletterSubscriber.objects.create(
            email=email
        )

    def verification_url(self, subscriber):
        return reverse(
            "newsletter:verify",
            kwargs={
                "token": subscriber.verification_token,
            },
        )

    def unsubscribe_url(self, subscriber):
        return reverse(
            "newsletter:unsubscribe",
            kwargs={
                "token": subscriber.unsubscribe_token,
            },
        )

    def test_subscribe_get_is_not_allowed(self):
        response = self.client.get(self.subscribe_url)
        self.assertEqual(response.status_code, 405)

    @patch(
        "newsletter.views._rate_limited",
        return_value=False,
    )
    def test_new_subscription(self, mock_rate_limit):
        response = self.client.post(
            self.subscribe_url,
            {"email": "NEW@Example.COM"},
        )

        self.assertEqual(response.status_code, 200)

        subscriber = NewsletterSubscriber.objects.get(
            email="new@example.com"
        )

        job = NewsletterEmailOutbox.objects.get(
            subscriber=subscriber
        )

        self.assertEqual(
            job.kind,
            NewsletterEmailOutbox.Kind.VERIFICATION,
        )
        self.assertEqual(
            job.status,
            NewsletterEmailOutbox.Status.PENDING,
        )

    @patch(
        "newsletter.views._rate_limited",
        return_value=False,
    )
    def test_duplicate_subscription_is_private(
        self,
        mock_rate_limit,
    ):
        self.create_subscriber()

        response = self.client.post(
            self.subscribe_url,
            {"email": "developer@example.com"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            b"If this email address is eligible",
            response.content,
        )
        self.assertEqual(
            NewsletterEmailOutbox.objects.count(),
            0,
        )

    @patch(
        "newsletter.views._rate_limited",
        return_value=False,
    )
    def test_invalid_email_is_rejected(
        self,
        mock_rate_limit,
    ):
        response = self.client.post(
            self.subscribe_url,
            {"email": "invalid-email"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            NewsletterSubscriber.objects.count(),
            0,
        )

    @patch(
        "newsletter.views._rate_limited",
        return_value=True,
    )
    def test_rate_limit_is_enforced(
        self,
        mock_rate_limit,
    ):
        response = self.client.post(
            self.subscribe_url,
            {"email": "limited@example.com"},
        )

        self.assertEqual(response.status_code, 429)
        self.assertFalse(
            NewsletterSubscriber.objects.filter(
                email="limited@example.com"
            ).exists()
        )

    @patch(
        "newsletter.views._rate_limited",
        side_effect=RuntimeError("Cache unavailable"),
    )
    def test_cache_failure_fails_closed(
        self,
        mock_rate_limit,
    ):
        response = self.client.post(
            self.subscribe_url,
            {"email": "failure@example.com"},
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            NewsletterSubscriber.objects.count(),
            0,
        )

    @patch(
        "newsletter.workflows.enqueue_newsletter_email",
        side_effect=RuntimeError("Queue unavailable"),
    )
    @patch(
        "newsletter.views._rate_limited",
        return_value=False,
    )
    def test_enqueue_failure_rolls_back_subscription(
        self,
        mock_rate_limit,
        mock_enqueue,
    ):
        response = self.client.post(
            self.subscribe_url,
            {"email": "failure@example.com"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            NewsletterSubscriber.objects.filter(
                email="failure@example.com"
            ).exists()
        )

    def test_valid_verification_activates_subscriber(self):
        subscriber = self.create_subscriber()

        response = self.client.post(
            self.verification_url(subscriber)
        )

        subscriber.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertTrue(subscriber.is_verified)

        job = NewsletterEmailOutbox.objects.get(
            subscriber=subscriber
        )
        self.assertEqual(
            job.kind,
            NewsletterEmailOutbox.Kind.WELCOME,
        )

    def test_verification_link_cannot_be_reused(self):
        subscriber = self.create_subscriber()
        url = self.verification_url(subscriber)

        first = self.client.post(url)
        second = self.client.post(url)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 400)
        self.assertEqual(
            NewsletterEmailOutbox.objects.count(),
            1,
        )

    def test_verification_get_does_not_activate_subscriber(self):
        subscriber = self.create_subscriber()

        response = self.client.get(
            self.verification_url(subscriber)
        )

        subscriber.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.PENDING,
        )
        self.assertTemplateUsed(
            response,
            "newsletter/verify.html",
        )

    def test_verification_requires_csrf_token(self):
        subscriber = self.create_subscriber()

        csrf_client = Client(
            enforce_csrf_checks=True
        )

        response = csrf_client.post(
            self.verification_url(subscriber)
        )

        self.assertEqual(response.status_code, 403)
        subscriber.refresh_from_db()
        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.PENDING,
        )

    def test_invalid_verification_token(self):
        response = self.client.post(
            reverse(
                "newsletter:verify",
                kwargs={"token": uuid.uuid4()},
            )
        )
        self.assertEqual(response.status_code, 400)

    def test_unsubscribe_get_does_not_change_status(self):
        subscriber = self.create_subscriber()
        subscriber.activate()

        response = self.client.get(
            self.unsubscribe_url(subscriber)
        )

        subscriber.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.ACTIVE,
        )

    def test_unsubscribe_post_changes_status(self):
        subscriber = self.create_subscriber()
        subscriber.activate()

        response = self.client.post(
            self.unsubscribe_url(subscriber)
        )

        subscriber.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.UNSUBSCRIBED,
        )

    def test_unsubscribe_link_cannot_be_reused(self):
        subscriber = self.create_subscriber()
        subscriber.activate()

        url = self.unsubscribe_url(subscriber)

        first = self.client.post(url)
        second = self.client.post(url)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 400)

    def test_invalid_unsubscribe_token(self):
        response = self.client.post(
            reverse(
                "newsletter:unsubscribe",
                kwargs={"token": uuid.uuid4()},
            )
        )
        self.assertEqual(response.status_code, 400)

    def test_unsubscribe_rejects_put(self):
        subscriber = self.create_subscriber()
        subscriber.activate()

        response = self.client.put(
            self.unsubscribe_url(subscriber)
        )
        self.assertEqual(response.status_code, 405)

    def test_subscription_requires_csrf_token(self):
        csrf_client = Client(
            enforce_csrf_checks=True
        )

        response = csrf_client.post(
            self.subscribe_url,
            {"email": "csrf@example.com"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            NewsletterSubscriber.objects.filter(
                email="csrf@example.com"
            ).exists()
        )

    def test_unsubscribe_requires_csrf_token(self):
        subscriber = self.create_subscriber()
        subscriber.activate()

        csrf_client = Client(
            enforce_csrf_checks=True
        )

        response = csrf_client.post(
            self.unsubscribe_url(subscriber)
        )

        self.assertEqual(response.status_code, 403)
        subscriber.refresh_from_db()
        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.ACTIVE,
        )
