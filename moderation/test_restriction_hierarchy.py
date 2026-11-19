
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from moderation.models import AccountRestriction
from moderation.restriction_services import (
    get_active_restrictions,
    is_feature_restricted,
    require_feature_access,
)


User = get_user_model()


class RestrictionHierarchyTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            email="hierarchy-user@example.com",
            password="SecureTestPassword#2026",
            is_email_verified=True,
        )

        cls.other_user = User.objects.create_user(
            email="hierarchy-other@example.com",
            password="SecureTestPassword#2026",
            is_email_verified=True,
        )

        cls.moderator = User.objects.create_superuser(
            email="hierarchy-moderator@example.com",
            password="SecureTestPassword#2026",
            is_email_verified=True,
        )

    def create_restriction(
        self,
        restriction_type,
        user=None,
        expires_at=None,
        revoked_at=None,
    ):
        return AccountRestriction.objects.create(
            user=user or self.user,
            restriction_type=restriction_type,
            reason="Restriction hierarchy security test.",
            issued_by=self.moderator,
            expires_at=expires_at,
            revoked_at=revoked_at,
            revoked_by=self.moderator if revoked_at else None,
        )

    def test_unrestricted_user_can_access_all_features(self):
        for feature in AccountRestriction.RestrictionType.values:
            with self.subTest(feature=feature):
                self.assertFalse(
                    is_feature_restricted(self.user, feature)
                )
                self.assertIsNone(
                    require_feature_access(self.user, feature)
                )

    def test_platform_restriction_blocks_all_features(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.PLATFORM
        )

        for feature in AccountRestriction.RestrictionType.values:
            with self.subTest(feature=feature):
                self.assertTrue(
                    is_feature_restricted(self.user, feature)
                )
                with self.assertRaises(ValidationError):
                    require_feature_access(self.user, feature)

    def test_community_restriction_only_blocks_community(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.COMMUNITY
        )

        for feature in AccountRestriction.RestrictionType.values:
            with self.subTest(feature=feature):
                self.assertEqual(
                    is_feature_restricted(self.user, feature),
                    feature == AccountRestriction.RestrictionType.COMMUNITY,
                )

    def test_chat_restriction_only_blocks_chat(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.CHAT
        )

        for feature in AccountRestriction.RestrictionType.values:
            with self.subTest(feature=feature):
                self.assertEqual(
                    is_feature_restricted(self.user, feature),
                    feature == AccountRestriction.RestrictionType.CHAT,
                )

    def test_projects_restriction_only_blocks_projects(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.PROJECTS
        )

        for feature in AccountRestriction.RestrictionType.values:
            with self.subTest(feature=feature):
                self.assertEqual(
                    is_feature_restricted(self.user, feature),
                    feature == AccountRestriction.RestrictionType.PROJECTS,
                )

    def test_multiple_feature_restrictions_combine(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.CHAT
        )
        self.create_restriction(
            AccountRestriction.RestrictionType.COMMUNITY
        )

        self.assertTrue(
            is_feature_restricted(
                self.user,
                AccountRestriction.RestrictionType.CHAT,
            )
        )
        self.assertTrue(
            is_feature_restricted(
                self.user,
                AccountRestriction.RestrictionType.COMMUNITY,
            )
        )
        self.assertFalse(
            is_feature_restricted(
                self.user,
                AccountRestriction.RestrictionType.PROJECTS,
            )
        )
        self.assertFalse(
            is_feature_restricted(
                self.user,
                AccountRestriction.RestrictionType.PLATFORM,
            )
        )

    def test_expired_restriction_does_not_block_access(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.PLATFORM,
            expires_at=timezone.now() - timedelta(minutes=1),
        )

        for feature in AccountRestriction.RestrictionType.values:
            with self.subTest(feature=feature):
                self.assertFalse(
                    is_feature_restricted(self.user, feature)
                )

    def test_revoked_restriction_does_not_block_access(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.PLATFORM,
            revoked_at=timezone.now(),
        )

        for feature in AccountRestriction.RestrictionType.values:
            with self.subTest(feature=feature):
                self.assertFalse(
                    is_feature_restricted(self.user, feature)
                )

    def test_active_restrictions_exclude_expired_and_revoked(self):
        active = self.create_restriction(
            AccountRestriction.RestrictionType.CHAT
        )
        self.create_restriction(
            AccountRestriction.RestrictionType.COMMUNITY,
            expires_at=timezone.now() - timedelta(minutes=1),
        )
        self.create_restriction(
            AccountRestriction.RestrictionType.PROJECTS,
            revoked_at=timezone.now(),
        )

        restrictions = get_active_restrictions(self.user)

        self.assertEqual(restrictions.count(), 1)
        self.assertEqual(restrictions.first().pk, active.pk)

    def test_restrictions_do_not_affect_other_users(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.PLATFORM
        )

        for feature in AccountRestriction.RestrictionType.values:
            with self.subTest(feature=feature):
                self.assertFalse(
                    is_feature_restricted(self.other_user, feature)
                )

    def test_anonymous_user_has_no_restriction_records(self):
        anonymous = AnonymousUser()

        self.assertFalse(
            get_active_restrictions(anonymous).exists()
        )

    def test_none_user_has_no_restriction_records(self):
        self.assertFalse(
            get_active_restrictions(None).exists()
        )

    def test_invalid_feature_is_rejected(self):
        with self.assertRaises(ValueError):
            is_feature_restricted(
                self.user,
                "INVALID_FEATURE",
            )

    def test_invalid_feature_is_rejected_by_enforcement(self):
        with self.assertRaises(ValueError):
            require_feature_access(
                self.user,
                "INVALID_FEATURE",
            )

    def test_revoking_platform_restriction_restores_access(self):
        restriction = self.create_restriction(
            AccountRestriction.RestrictionType.PLATFORM
        )

        self.assertTrue(
            is_feature_restricted(
                self.user,
                AccountRestriction.RestrictionType.CHAT,
            )
        )

        restriction.revoked_at = timezone.now()
        restriction.revoked_by = self.moderator
        restriction.save(
            update_fields=["revoked_at", "revoked_by"]
        )

        self.assertFalse(
            is_feature_restricted(
                self.user,
                AccountRestriction.RestrictionType.CHAT,
            )
        )

    def test_platform_restriction_overrides_existing_chat_restriction(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.CHAT
        )
        self.create_restriction(
            AccountRestriction.RestrictionType.PLATFORM
        )

        self.assertTrue(
            is_feature_restricted(
                self.user,
                AccountRestriction.RestrictionType.COMMUNITY,
            )
        )
        self.assertTrue(
            is_feature_restricted(
                self.user,
                AccountRestriction.RestrictionType.PROJECTS,
            )
        )

    def test_expired_platform_does_not_override_active_chat_restriction(self):
        self.create_restriction(
            AccountRestriction.RestrictionType.PLATFORM,
            expires_at=timezone.now() - timedelta(minutes=1),
        )
        self.create_restriction(
            AccountRestriction.RestrictionType.CHAT
        )

        self.assertTrue(
            is_feature_restricted(
                self.user,
                AccountRestriction.RestrictionType.CHAT,
            )
        )
        self.assertFalse(
            is_feature_restricted(
                self.user,
                AccountRestriction.RestrictionType.COMMUNITY,
            )
        )
        self.assertFalse(
            is_feature_restricted(
                self.user,
                AccountRestriction.RestrictionType.PROJECTS,
            )
        )
