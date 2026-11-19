
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse

from .forms import ContactRequestForm
from .models import ContactRequest


User = get_user_model()


class ContactFormTests(TestCase):

    def valid_data(self):
        return {
            "name": "Test Developer",
            "email": "developer@example.com",
            "subject": "Help with my account",
            "category": ContactRequest.Category.ACCOUNT,
            "message": (
                "I need assistance with my DeCode "
                "developer account settings."
            ),
            "website": "",
        }

    def test_valid_form(self):
        form = ContactRequestForm(data=self.valid_data())
        self.assertTrue(form.is_valid(), form.errors)

    def test_name_too_short(self):
        data = self.valid_data()
        data["name"] = "A"

        form = ContactRequestForm(data=data)

        self.assertFalse(form.is_valid())
        self.assertIn("name", form.errors)

    def test_subject_too_short(self):
        data = self.valid_data()
        data["subject"] = "Hi"

        form = ContactRequestForm(data=data)

        self.assertFalse(form.is_valid())
        self.assertIn("subject", form.errors)

    def test_message_too_short(self):
        data = self.valid_data()
        data["message"] = "Short"

        form = ContactRequestForm(data=data)

        self.assertFalse(form.is_valid())
        self.assertIn("message", form.errors)

    def test_invalid_email(self):
        data = self.valid_data()
        data["email"] = "invalid-email"

        form = ContactRequestForm(data=data)

        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

    def test_honeypot_rejects_spam(self):
        data = self.valid_data()
        data["website"] = "https://spam.example"

        form = ContactRequestForm(data=data)

        self.assertFalse(form.is_valid())
        self.assertIn("website", form.errors)


class ContactViewTests(TestCase):

    def setUp(self):
        cache.clear()

        self.contact_url = reverse("support:contact")
        self.success_url = reverse("support:contact_success")

        self.data = {
            "name": "Test Developer",
            "email": "developer@example.com",
            "subject": "Help with my account",
            "category": ContactRequest.Category.ACCOUNT,
            "message": (
                "I need assistance with my DeCode "
                "developer account settings."
            ),
            "website": "",
        }

    def tearDown(self):
        cache.clear()

    def test_contact_page_loads(self):
        response = self.client.get(self.contact_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "support/contact.html",
        )

    def test_success_page_loads(self):
        response = self.client.get(self.success_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "support/contact_success.html",
        )

    def test_anonymous_submission(self):
        response = self.client.post(
            self.contact_url,
            self.data,
        )

        self.assertRedirects(
            response,
            self.success_url,
        )

        self.assertEqual(
            ContactRequest.objects.count(),
            1,
        )

        contact = ContactRequest.objects.get()

        self.assertIsNone(contact.user)
        self.assertEqual(
            contact.email,
            "developer@example.com",
        )
        self.assertEqual(
            contact.status,
            ContactRequest.Status.NEW,
        )

    def test_invalid_submission_not_saved(self):
        data = self.data.copy()
        data["message"] = "Too short"

        response = self.client.post(
            self.contact_url,
            data,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            ContactRequest.objects.count(),
            0,
        )

    def test_honeypot_submission_not_saved(self):
        data = self.data.copy()
        data["website"] = "spam-content"

        response = self.client.post(
            self.contact_url,
            data,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            ContactRequest.objects.count(),
            0,
        )

    def test_rate_limit(self):
        for _ in range(3):
            response = self.client.post(
                self.contact_url,
                self.data,
            )
            self.assertEqual(
                response.status_code,
                302,
            )

        response = self.client.post(
            self.contact_url,
            self.data,
        )

        self.assertEqual(
            response.status_code,
            429,
        )

        self.assertEqual(
            ContactRequest.objects.count(),
            3,
        )

    def test_csrf_protection(self):
        client = Client(
            enforce_csrf_checks=True,
        )

        response = client.post(
            self.contact_url,
            self.data,
        )

        self.assertEqual(
            response.status_code,
            403,
        )

        self.assertEqual(
            ContactRequest.objects.count(),
            0,
        )

    def test_get_does_not_create_request(self):
        self.client.get(self.contact_url)

        self.assertEqual(
            ContactRequest.objects.count(),
            0,
        )

    def test_invalid_http_method(self):
        response = self.client.put(
            self.contact_url,
            data="invalid",
            content_type="text/plain",
        )

        self.assertEqual(
            response.status_code,
            405,
        )

    def test_authenticated_submission(self):
        user = User.objects.create_user(
            email="member@example.com",
            password="StrongTestPassword123!",
        )

        self.client.force_login(user)

        response = self.client.post(
            self.contact_url,
            self.data,
        )

        self.assertEqual(
            response.status_code,
            302,
        )

        contact = ContactRequest.objects.get()

        self.assertEqual(
            contact.user,
            user,
        )

    def test_authenticated_form_prefills_email(self):
        user = User.objects.create_user(
            email="member@example.com",
            password="StrongTestPassword123!",
        )

        self.client.force_login(user)

        response = self.client.get(
            self.contact_url,
        )

        self.assertEqual(
            response.context["form"].initial["email"],
            "member@example.com",
        )


class ContactAdminTests(TestCase):

    def test_contact_model_registered(self):
        self.assertIn(
            ContactRequest,
            admin.site._registry,
        )

    def test_admin_disallows_manual_creation(self):
        model_admin = admin.site._registry[
            ContactRequest
        ]

        self.assertFalse(
            model_admin.has_add_permission(
                request=None,
            )
        )

    def test_admin_protects_submitted_fields(self):
        model_admin = admin.site._registry[
            ContactRequest
        ]

        protected_fields = {
            "user",
            "name",
            "email",
            "subject",
            "category",
            "message",
            "created_at",
            "updated_at",
        }

        self.assertTrue(
            protected_fields.issubset(
                set(model_admin.readonly_fields)
            )
        )

    def test_admin_status_and_notes_editable(self):
        model_admin = admin.site._registry[
            ContactRequest
        ]

        self.assertIn(
            "status",
            model_admin.fields,
        )
        self.assertIn(
            "admin_notes",
            model_admin.fields,
        )
