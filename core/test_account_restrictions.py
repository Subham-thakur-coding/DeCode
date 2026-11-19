
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from moderation.models import AccountRestriction


User = get_user_model()


class CoreAccountRestrictionTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            email="core-user@example.com",
            password="SecureTestPassword#2026",
            is_email_verified=True,
        )

        cls.moderator = User.objects.create_superuser(
            email="core-moderator@example.com",
            password="SecureTestPassword#2026",
            is_email_verified=True,
        )

    def create_restriction(
        self,
        restriction_type,
        expires_at=None,
        revoked_at=None,
    ):
        return AccountRestriction.objects.create(
            user=self.user,
            restriction_type=restriction_type,
            reason="Core security regression test.",
            issued_by=self.moderator,
            expires_at=expires_at,
            revoked_at=revoked_at,
            revoked_by=self.moderator if revoked_at else None,
        )

    def test_anonymous_user_can_access_homepage(self):
        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/home.html")

    def test_authenticated_user_can_access_homepage(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.status_code, 200)

    def test_platform_restricted_user_can_access_homepage(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.PLATFORM
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.status_code, 200)

    def test_community_restricted_user_can_access_homepage(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.COMMUNITY
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.status_code, 200)

    def test_chat_restricted_user_can_access_homepage(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.CHAT
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.status_code, 200)

    def test_projects_restricted_user_can_access_homepage(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.PROJECTS
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.status_code, 200)

    def test_expired_restriction_does_not_block_homepage(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.PLATFORM,
            expires_at=timezone.now() - timedelta(minutes=1),
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.status_code, 200)

    def test_revoked_restriction_does_not_block_homepage(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.PLATFORM,
            revoked_at=timezone.now(),
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.status_code, 200)

    def test_homepage_does_not_remove_platform_restriction(self):
        restriction = self.create_restriction(
            AccountRestriction.RestrictionType.PLATFORM
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.status_code, 200)

        restriction.refresh_from_db()

        self.assertIsNone(restriction.revoked_at)
        self.assertTrue(restriction.is_currently_active)
