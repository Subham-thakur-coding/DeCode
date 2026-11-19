
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import resolve, reverse

from . import views


User = get_user_model()


# ==========================================================
# TERMS OF SERVICE TESTS
# ==========================================================


class TermsOfServiceTests(TestCase):

    def setUp(self):
        self.url = reverse("core:terms")

    def test_terms_url_is_correct(self):
        self.assertEqual(
            self.url,
            "/terms/",
        )

    def test_terms_url_resolves_to_correct_view(self):
        match = resolve(self.url)

        self.assertEqual(
            match.func,
            views.terms,
        )

    def test_anonymous_user_can_access_terms(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

    def test_terms_uses_correct_template(self):
        response = self.client.get(self.url)

        self.assertTemplateUsed(
            response,
            "core/terms.html",
        )

    def test_terms_contains_main_heading(self):
        response = self.client.get(self.url)

        self.assertContains(
            response,
            "Terms of",
        )

        self.assertContains(
            response,
            "Service",
        )

    def test_terms_contains_important_sections(self):
        response = self.client.get(self.url)

        required_sections = (
            "Acceptance of Terms",
            "Eligibility",
            "Accounts &amp; Authentication",
            "Projects &amp; Collaboration",
            "User Content &amp; Intellectual Property",
            "Moderation &amp; Enforcement",
            "Security &amp; Responsible Use",
            "Limitation of Liability",
            "Suspension &amp; Termination",
            "Applicable Law &amp; Disputes",
        )

        for section in required_sections:
            with self.subTest(section=section):
                self.assertContains(
                    response,
                    section,
                    html=False,
                )

    def test_terms_contains_contact_link(self):
        response = self.client.get(self.url)

        contact_url = reverse("support:contact")

        self.assertContains(
            response,
            f'href="{contact_url}"',
        )

    def test_terms_contains_navigation_anchors(self):
        response = self.client.get(self.url)

        for anchor in (
            "acceptance",
            "eligibility",
            "accounts",
            "projects",
            "content",
            "moderation",
            "security",
            "liability",
            "termination",
            "law",
            "contact",
        ):
            with self.subTest(anchor=anchor):
                self.assertContains(
                    response,
                    f'id="{anchor}"',
                )

    def test_authenticated_user_can_access_terms(self):
        user = User.objects.create_user(
            email="terms-test@example.com",
            password="TestPassword123!",
        )

        self.client.force_login(user)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

    def test_terms_rejects_post_request(self):
        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            405,
        )


# ==========================================================
# PRIVACY POLICY TESTS
# ==========================================================


class PrivacyPolicyTests(TestCase):

    def setUp(self):
        self.url = reverse("core:privacy")

    def test_privacy_url_is_correct(self):
        self.assertEqual(
            self.url,
            "/privacy/",
        )

    def test_privacy_url_resolves_to_correct_view(self):
        match = resolve(self.url)

        self.assertEqual(
            match.func,
            views.privacy,
        )

    def test_anonymous_user_can_access_privacy(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

    def test_privacy_uses_correct_template(self):
        response = self.client.get(self.url)

        self.assertTemplateUsed(
            response,
            "core/privacy.html",
        )

    def test_privacy_contains_main_heading(self):
        response = self.client.get(self.url)

        self.assertContains(
            response,
            "Privacy",
        )

        self.assertContains(
            response,
            "Policy",
        )

    def test_privacy_contains_important_sections(self):
        response = self.client.get(self.url)

        required_sections = (
            "Privacy Overview",
            "Information We Collect",
            "Authentication &amp; GitHub",
            "How Information Is Used",
            "Private Messages &amp; Group Conversations",
            "Information Sharing",
            "Cookies &amp; Session Technologies",
            "Security Measures",
            "Data Retention",
            "Your Privacy Choices &amp; Rights",
            "International Data Processing",
            "Children's Privacy",
        )

        for section in required_sections:
            with self.subTest(section=section):
                self.assertContains(
                    response,
                    section,
                    html=False,
                )

    def test_privacy_contains_contact_link(self):
        response = self.client.get(self.url)

        contact_url = reverse("support:contact")

        self.assertContains(
            response,
            f'href="{contact_url}"',
        )

    def test_privacy_contains_navigation_anchors(self):
        response = self.client.get(self.url)

        for anchor in (
            "overview",
            "collection",
            "authentication",
            "usage",
            "visibility",
            "messaging",
            "sharing",
            "cookies",
            "security",
            "retention",
            "rights",
            "moderation",
            "third-party",
            "international",
            "children",
            "updates",
            "contact",
        ):
            with self.subTest(anchor=anchor):
                self.assertContains(
                    response,
                    f'id="{anchor}"',
                )

    def test_authenticated_user_can_access_privacy(self):
        user = User.objects.create_user(
            email="privacy-test@example.com",
            password="TestPassword123!",
        )

        self.client.force_login(user)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

    def test_privacy_rejects_post_request(self):
        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            405,
        )


# ==========================================================
# COMMUNITY GUIDELINES TESTS
# ==========================================================


class CommunityGuidelinesTests(TestCase):

    def setUp(self):
        self.url = reverse("core:community_guidelines")

    def test_guidelines_url_is_correct(self):
        self.assertEqual(
            self.url,
            "/community-guidelines/",
        )

    def test_guidelines_url_resolves_to_correct_view(self):
        match = resolve(self.url)

        self.assertEqual(
            match.func,
            views.community_guidelines,
        )

    def test_anonymous_user_can_access_guidelines(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

    def test_guidelines_uses_correct_template(self):
        response = self.client.get(self.url)

        self.assertTemplateUsed(
            response,
            "core/community_guidelines.html",
        )

    def test_guidelines_contains_main_heading(self):
        response = self.client.get(self.url)

        self.assertContains(
            response,
            "Community",
        )

        self.assertContains(
            response,
            "Guidelines",
        )

    def test_guidelines_contains_important_sections(self):
        response = self.client.get(self.url)

        required_sections = (
            "Our Community Purpose",
            "Treat Others With Respect",
            "No Harassment or Abuse",
            "Content &amp; Discussion Standards",
            "Responsible Project Collaboration",
            "Respect Intellectual Property",
            "Messaging &amp; Connections",
            "No Spam, Fraud, or Manipulation",
            "Security &amp; Responsible Development",
            "Protect Privacy &amp; Confidentiality",
            "Reporting Violations",
            "Moderation &amp; Enforcement",
            "Shared Responsibility",
        )

        for section in required_sections:
            with self.subTest(section=section):
                self.assertContains(
                    response,
                    section,
                    html=False,
                )

    def test_guidelines_contains_contact_link(self):
        response = self.client.get(self.url)

        contact_url = reverse("support:contact")

        self.assertContains(
            response,
            f'href="{contact_url}"',
        )

    def test_guidelines_contains_navigation_anchors(self):
        response = self.client.get(self.url)

        for anchor in (
            "purpose",
            "respect",
            "harassment",
            "content",
            "collaboration",
            "ownership",
            "messaging",
            "spam",
            "security",
            "privacy",
            "reporting",
            "moderation",
            "responsibility",
            "updates",
            "contact",
        ):
            with self.subTest(anchor=anchor):
                self.assertContains(
                    response,
                    f'id="{anchor}"',
                )

    def test_authenticated_user_can_access_guidelines(self):
        user = User.objects.create_user(
            email="guidelines-test@example.com",
            password="TestPassword123!",
        )

        self.client.force_login(user)

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

    def test_guidelines_rejects_post_request(self):
        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            405,
        )
