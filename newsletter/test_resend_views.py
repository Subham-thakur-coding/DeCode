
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
class NewsletterResendViewTests(TestCase):

    def setUp(self):
        self.url = reverse("newsletter:resend")

    def create_pending(self, email="pending@example.com"):
        return NewsletterSubscriber.objects.create(
            email=email
        )

    def test_resend_page_is_accessible(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "newsletter/resend.html",
        )
        self.assertContains(
            response,
            "Resend Verification",
        )

    def test_get_does_not_change_subscription(self):
        subscriber = self.create_pending()
        old_token = subscriber.verification_token

        response = self.client.get(self.url)
        subscriber.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            subscriber.verification_token,
            old_token,
        )

    @patch(
        "newsletter.views._rate_limited",
        return_value=False,
    )
    def test_pending_subscriber_can_request_resend(
        self,
        mock_rate_limited,
    ):
        subscriber = self.create_pending()
        old_token = subscriber.verification_token

        response = self.client.post(
            self.url,
            {"email": subscriber.email},
        )

        subscriber.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(
            subscriber.verification_token,
            old_token,
        )

        self.assertEqual(
            NewsletterEmailOutbox.objects.filter(
                subscriber=subscriber,
                kind=NewsletterEmailOutbox.Kind.VERIFICATION,
            ).count(),
            1,
        )

    @patch(
        "newsletter.views._rate_limited",
        return_value=False,
    )
    def test_unknown_email_returns_generic_response(
        self,
        mock_rate_limited,
    ):
        response = self.client.post(
            self.url,
            {"email": "unknown@example.com"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Verification request received",
        )
        self.assertEqual(
            NewsletterEmailOutbox.objects.count(),
            0,
        )

    @patch(
        "newsletter.views._rate_limited",
        return_value=False,
    )
    def test_active_subscriber_is_not_resend_eligible(
        self,
        mock_rate_limited,
    ):
        subscriber = self.create_pending(
            "active@example.com"
        )
        subscriber.activate()
        old_token = subscriber.verification_token

        response = self.client.post(
            self.url,
            {"email": subscriber.email},
        )

        subscriber.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.ACTIVE,
        )
        self.assertEqual(
            subscriber.verification_token,
            old_token,
        )
        self.assertEqual(
            NewsletterEmailOutbox.objects.count(),
            0,
        )

    @patch(
        "newsletter.views._rate_limited",
        return_value=False,
    )
    def test_unsubscribed_subscriber_is_not_reactivated(
        self,
        mock_rate_limited,
    ):
        subscriber = self.create_pending(
            "unsubscribed@example.com"
        )
        subscriber.activate()
        subscriber.unsubscribe()

        response = self.client.post(
            self.url,
            {"email": subscriber.email},
        )

        subscriber.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            subscriber.status,
            NewsletterSubscriber.Status.UNSUBSCRIBED,
        )
        self.assertEqual(
            NewsletterEmailOutbox.objects.count(),
            0,
        )

    def test_invalid_email_is_rejected(self):
        response = self.client.post(
            self.url,
            {"email": "not-an-email"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertTemplateUsed(
            response,
            "newsletter/resend.html",
        )

    @patch(
        "newsletter.views._rate_limited",
        return_value=True,
    )
    def test_resend_rate_limit_is_enforced(
        self,
        mock_rate_limited,
    ):
        response = self.client.post(
            self.url,
            {"email": "limited@example.com"},
        )
        self.assertEqual(response.status_code, 429)

    @patch(
        "newsletter.views._rate_limited",
        side_effect=RuntimeError("Cache unavailable"),
    )
    def test_resend_cache_failure_fails_closed(
        self,
        mock_rate_limited,
    ):
        response = self.client.post(
            self.url,
            {"email": "limited@example.com"},
        )
        self.assertEqual(response.status_code, 503)

    def test_resend_requires_csrf_token(self):
        csrf_client = Client(
            enforce_csrf_checks=True
        )

        response = csrf_client.post(
            self.url,
            {"email": "csrf@example.com"},
        )
        self.assertEqual(response.status_code, 403)

    def test_resend_rejects_put(self):
        response = self.client.put(self.url)
        self.assertEqual(response.status_code, 405)

    @patch(
        "newsletter.workflows.enqueue_newsletter_email",
        side_effect=RuntimeError("Queue unavailable"),
    )
    @patch(
        "newsletter.views._rate_limited",
        return_value=False,
    )
    def test_enqueue_failure_returns_generic_response(
        self,
        mock_rate_limited,
        mock_enqueue,
    ):
        subscriber = self.create_pending(
            "failure@example.com"
        )
        old_token = subscriber.verification_token

        response = self.client.post(
            self.url,
            {"email": subscriber.email},
        )

        subscriber.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Verification request received",
        )
        self.assertEqual(
            subscriber.verification_token,
            old_token,
        )
        self.assertEqual(
            NewsletterEmailOutbox.objects.count(),
            0,
        )

    def test_resend_page_disables_caching(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response["Cache-Control"],
            "no-store",
        )
        self.assertEqual(
            response["Referrer-Policy"],
            "no-referrer",
        )
