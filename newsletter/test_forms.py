
from django.test import SimpleTestCase

from .forms import NewsletterSubscriptionForm


class NewsletterSubscriptionFormTests(SimpleTestCase):

    def test_valid_email_is_accepted(self):
        form = NewsletterSubscriptionForm(
            data={
                "email": "developer@example.com",
            }
        )

        self.assertTrue(form.is_valid())

        self.assertEqual(
            form.cleaned_data["email"],
            "developer@example.com",
        )

    def test_email_is_normalized(self):
        form = NewsletterSubscriptionForm(
            data={
                "email": "  Developer@Example.COM  ",
            }
        )

        self.assertTrue(form.is_valid())

        self.assertEqual(
            form.cleaned_data["email"],
            "developer@example.com",
        )

    def test_empty_email_is_rejected(self):
        form = NewsletterSubscriptionForm(
            data={
                "email": "",
            }
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "email",
            form.errors,
        )

    def test_invalid_email_is_rejected(self):
        form = NewsletterSubscriptionForm(
            data={
                "email": "not-an-email",
            }
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "email",
            form.errors,
        )

    def test_email_without_domain_is_rejected(self):
        form = NewsletterSubscriptionForm(
            data={
                "email": "developer@",
            }
        )

        self.assertFalse(form.is_valid())

    def test_email_exceeding_max_length_is_rejected(self):
        long_email = (
            "a" * 245
            + "@example.com"
        )

        form = NewsletterSubscriptionForm(
            data={
                "email": long_email,
            }
        )

        self.assertFalse(form.is_valid())

    def test_email_field_is_required(self):
        form = NewsletterSubscriptionForm(
            data={}
        )

        self.assertFalse(form.is_valid())

        self.assertIn(
            "email",
            form.errors,
        )

    def test_form_does_not_require_authentication(self):
        form = NewsletterSubscriptionForm(
            data={
                "email": "guest@example.com",
            }
        )

        self.assertTrue(form.is_valid())
