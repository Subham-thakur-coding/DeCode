
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from moderation.models import AccountRestriction

from .models import DeveloperProfile, Skill
from .views import require_profile_write_access


User = get_user_model()


class ProfileAccountRestrictionTests(TestCase):
    """
    Regression tests for PLATFORM restriction enforcement
    on developer profile updates.
    """

    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            email="profile-security-alice@example.com",
            password="TestPassword123!",
            first_name="Alice",
        )

        cls.bob = User.objects.create_user(
            email="profile-security-bob@example.com",
            password="TestPassword123!",
            first_name="Bob",
        )

        cls.moderator = User.objects.create_user(
            email="profile-security-moderator@example.com",
            password="TestPassword123!",
            first_name="Moderator",
        )

        cls.skill = Skill.objects.create(
            name="Profile Security Test Skill",
        )

    def setUp(self):
        self.profile, _ = DeveloperProfile.objects.get_or_create(
            user=self.alice,
        )

        self.profile.headline = "Original headline"
        self.profile.bio = "Original biography"
        self.profile.available_for_collaboration = True
        self.profile.save()

        self.client.force_login(self.alice)

    def restrict(
        self,
        *,
        user=None,
        restriction_type=AccountRestriction.RestrictionType.PLATFORM,
        expires_at=None,
        revoked=False,
    ):
        return AccountRestriction.objects.create(
            user=user or self.alice,
            restriction_type=restriction_type,
            reason="Automated profile security test.",
            issued_by=self.moderator,
            expires_at=expires_at,
            revoked_at=timezone.now() if revoked else None,
            revoked_by=self.moderator if revoked else None,
        )

    def profile_data(self, **overrides):
        data = {
            "username": self.profile.username,
            "headline": "Updated headline",
            "bio": "Updated biography",
            "location": "Test location",
            "experience_level": "JUNIOR",
            "available_for_collaboration": "on",
            "skills": [str(self.skill.pk)],
            "github_url": "",
            "linkedin_url": "",
            "portfolio_url": "",
        }

        data.update(overrides)
        return data

    def test_active_platform_restriction_blocks_write_permission(self):
        self.restrict()

        with self.assertRaises(ValidationError):
            require_profile_write_access(self.alice)

    def test_active_platform_restriction_blocks_profile_edit(self):
        self.restrict()

        response = self.client.post(
            reverse("profiles:edit"),
            self.profile_data(),
        )

        self.assertEqual(response.status_code, 200)

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.headline,
            "Original headline",
        )

        self.assertEqual(
            self.profile.bio,
            "Original biography",
        )

    def test_active_platform_restriction_blocks_username_change(self):
        self.restrict()

        original_username = self.profile.username

        response = self.client.post(
            reverse("profiles:edit"),
            self.profile_data(
                username="restricted-new-username",
            ),
        )

        self.assertEqual(response.status_code, 200)

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.username,
            original_username,
        )

    def test_active_platform_restriction_blocks_skill_changes(self):
        self.restrict()

        self.client.post(
            reverse("profiles:edit"),
            self.profile_data(),
        )

        self.profile.refresh_from_db()

        self.assertFalse(
            self.profile.skills.filter(
                pk=self.skill.pk,
            ).exists()
        )

    def test_active_platform_restriction_blocks_collaboration_change(self):
        self.restrict()

        data = self.profile_data()
        data.pop("available_for_collaboration")

        self.client.post(
            reverse("profiles:edit"),
            data,
        )

        self.profile.refresh_from_db()

        self.assertTrue(
            self.profile.available_for_collaboration
        )

    def test_active_platform_restriction_blocks_avatar_upload(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.restrict()

        original_avatar = self.profile.avatar.name

        fake_avatar = SimpleUploadedFile(
            "profile.png",
            b"not-an-image",
            content_type="image/png",
        )

        response = self.client.post(
            reverse("profiles:edit"),
            {
                **self.profile_data(),
                "avatar": fake_avatar,
            },
        )

        self.assertEqual(response.status_code, 200)

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.avatar.name,
            original_avatar,
        )

    def test_active_platform_restriction_allows_edit_page_get(self):
        self.restrict()

        response = self.client.get(
            reverse("profiles:edit")
        )

        self.assertEqual(response.status_code, 200)

    def test_active_platform_restriction_allows_profile_detail(self):
        self.restrict()

        response = self.client.get(
            reverse(
                "profiles:detail",
                kwargs={"username": self.profile.username},
            )
        )

        self.assertEqual(response.status_code, 200)

    def test_active_platform_restriction_allows_directory(self):
        self.restrict()

        response = self.client.get(
            reverse("profiles:directory")
        )

        self.assertEqual(response.status_code, 200)

    def test_active_platform_restriction_allows_my_profile(self):
        self.restrict()

        response = self.client.get(
            reverse("profiles:me")
        )

        self.assertRedirects(
            response,
            reverse(
                "profiles:detail",
                kwargs={"username": self.profile.username},
            ),
        )

    def test_expired_platform_restriction_allows_edit(self):
        self.restrict(
            expires_at=timezone.now() - timedelta(minutes=5)
        )

        response = self.client.post(
            reverse("profiles:edit"),
            self.profile_data(),
        )

        self.assertEqual(response.status_code, 302)

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.headline,
            "Updated headline",
        )

    def test_revoked_platform_restriction_allows_edit(self):
        self.restrict(revoked=True)

        response = self.client.post(
            reverse("profiles:edit"),
            self.profile_data(),
        )

        self.assertEqual(response.status_code, 302)

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.headline,
            "Updated headline",
        )

    def test_chat_restriction_does_not_block_edit(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.CHAT
        )

        response = self.client.post(
            reverse("profiles:edit"),
            self.profile_data(),
        )

        self.assertEqual(response.status_code, 302)

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.headline,
            "Updated headline",
        )

    def test_community_restriction_does_not_block_edit(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.COMMUNITY
        )

        response = self.client.post(
            reverse("profiles:edit"),
            self.profile_data(),
        )

        self.assertEqual(response.status_code, 302)

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.headline,
            "Updated headline",
        )

    def test_projects_restriction_does_not_block_edit(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.PROJECTS
        )

        response = self.client.post(
            reverse("profiles:edit"),
            self.profile_data(),
        )

        self.assertEqual(response.status_code, 302)

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.headline,
            "Updated headline",
        )

    def test_unrestricted_user_can_edit_profile(self):
        response = self.client.post(
            reverse("profiles:edit"),
            self.profile_data(),
        )

        self.assertEqual(response.status_code, 302)

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.headline,
            "Updated headline",
        )

        self.assertTrue(
            self.profile.skills.filter(
                pk=self.skill.pk,
            ).exists()
        )

    def test_anonymous_user_cannot_edit_profile(self):
        self.client.logout()

        response = self.client.post(
            reverse("profiles:edit"),
            self.profile_data(),
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.headline,
            "Original headline",
        )

    def test_restricted_user_cannot_edit_another_profile(self):
        self.restrict()

        bob_profile, _ = DeveloperProfile.objects.get_or_create(
            user=self.bob,
        )

        bob_profile.headline = "Bob's original headline"
        bob_profile.save()

        self.client.post(
            reverse("profiles:edit"),
            self.profile_data(
                headline="Attempted unauthorized update",
            ),
        )

        bob_profile.refresh_from_db()

        self.assertEqual(
            bob_profile.headline,
            "Bob's original headline",
        )

    def test_platform_restriction_does_not_delete_profile(self):
        original_pk = self.profile.pk

        self.restrict()

        self.client.post(
            reverse("profiles:edit"),
            self.profile_data(),
        )

        self.assertTrue(
            DeveloperProfile.objects.filter(
                pk=original_pk,
                user=self.alice,
            ).exists()
        )

    def test_missing_profile_is_not_created_for_restricted_user(self):
        bob_profile = DeveloperProfile.objects.filter(
            user=self.bob
        ).first()

        if bob_profile is not None:
            bob_profile.delete()

        self.restrict(user=self.bob)
        self.client.force_login(self.bob)

        response = self.client.get(
            reverse("profiles:me")
        )

        self.assertEqual(response.status_code, 302)

        self.assertFalse(
            DeveloperProfile.objects.filter(
                user=self.bob
            ).exists()
        )

    def test_missing_profile_is_not_created_by_restricted_edit(self):
        bob_profile = DeveloperProfile.objects.filter(
            user=self.bob
        ).first()

        if bob_profile is not None:
            bob_profile.delete()

        self.restrict(user=self.bob)
        self.client.force_login(self.bob)

        response = self.client.post(
            reverse("profiles:edit"),
            {
                "username": "bob-security-test",
                "headline": "Unauthorized",
            },
        )

        self.assertEqual(response.status_code, 302)

        self.assertFalse(
            DeveloperProfile.objects.filter(
                user=self.bob
            ).exists()
        )
