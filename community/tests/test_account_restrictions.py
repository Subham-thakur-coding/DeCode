
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from community.models import (
    CommunityPost,
    PostComment,
    PostLike,
)
from moderation.models import AccountRestriction


User = get_user_model()


class CommunityAccountRestrictionTests(TestCase):
    """
    Verify HTTP enforcement of Community and Platform
    restrictions while preserving existing read access.
    """

    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user(
            email="restriction-author@example.com",
            password="TestPassword123!",
        )

        cls.other_user = User.objects.create_user(
            email="restriction-other@example.com",
            password="TestPassword123!",
        )

        cls.moderator = User.objects.create_user(
            email="restriction-moderator@example.com",
            password="TestPassword123!",
        )

        cls.post = CommunityPost.objects.create(
            author=cls.author,
            content="Original community restriction test post",
        )

        cls.comment = PostComment.objects.create(
            post=cls.post,
            author=cls.author,
            content="Original restriction test comment",
        )

    def setUp(self):
        self.client.force_login(self.author)

    def restrict(
        self,
        user=None,
        restriction_type=AccountRestriction.RestrictionType.COMMUNITY,
        *,
        expires_at=None,
        revoked=False,
    ):
        return AccountRestriction.objects.create(
            user=user or self.author,
            restriction_type=restriction_type,
            reason="Community restriction security test",
            issued_by=self.moderator,
            expires_at=expires_at,
            revoked_at=timezone.now() if revoked else None,
            revoked_by=self.moderator if revoked else None,
        )

    def create_post_url(self):
        return reverse("community:create")

    def edit_post_url(self):
        return reverse(
            "community:edit",
            args=[self.post.pk],
        )

    def delete_post_url(self):
        return reverse(
            "community:delete",
            args=[self.post.pk],
        )

    def like_url(self):
        return reverse(
            "community:toggle_like",
            args=[self.post.pk],
        )

    def create_comment_url(self):
        return reverse(
            "community:create_comment",
            args=[self.post.pk],
        )

    def delete_comment_url(self):
        return reverse(
            "community:delete_comment",
            args=[self.post.pk, self.comment.pk],
        )

    def assert_json_forbidden(self, response):
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response["Content-Type"],
            "application/json",
        )
        self.assertFalse(response.json()["success"])
        self.assertIn(
            "restricted",
            response.json()["error"].lower(),
        )

    def test_community_restriction_blocks_post_creation(self):
        self.restrict()

        before = CommunityPost.objects.count()

        response = self.client.post(
            self.create_post_url(),
            {"content": "Blocked community post"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            CommunityPost.objects.count(),
            before,
        )

    def test_platform_restriction_blocks_post_creation(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.PLATFORM,
        )

        before = CommunityPost.objects.count()

        response = self.client.post(
            self.create_post_url(),
            {"content": "Blocked platform post"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            CommunityPost.objects.count(),
            before,
        )

    def test_community_restriction_blocks_post_edit(self):
        self.restrict()

        response = self.client.post(
            self.edit_post_url(),
            {"content": "Unauthorized modification"},
        )

        self.assertEqual(response.status_code, 403)

        self.post.refresh_from_db()
        self.assertEqual(
            self.post.content,
            "Original community restriction test post",
        )

    def test_community_restriction_blocks_post_deletion(self):
        self.restrict()

        response = self.client.post(
            self.delete_post_url(),
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(
            CommunityPost.objects.filter(
                pk=self.post.pk,
            ).exists()
        )

    def test_community_restriction_blocks_like(self):
        self.restrict()

        response = self.client.post(self.like_url())

        self.assert_json_forbidden(response)

        self.assertFalse(
            PostLike.objects.filter(
                post=self.post,
                user=self.author,
            ).exists()
        )

    def test_community_restriction_blocks_unlike(self):
        PostLike.objects.create(
            post=self.post,
            user=self.author,
        )

        self.restrict()

        response = self.client.post(self.like_url())

        self.assert_json_forbidden(response)

        self.assertTrue(
            PostLike.objects.filter(
                post=self.post,
                user=self.author,
            ).exists()
        )

    def test_community_restriction_blocks_comment_creation(self):
        self.restrict()

        before = PostComment.objects.count()

        response = self.client.post(
            self.create_comment_url(),
            {"content": "Blocked comment"},
        )

        self.assert_json_forbidden(response)
        self.assertEqual(
            PostComment.objects.count(),
            before,
        )

    def test_platform_restriction_blocks_comment_creation(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.PLATFORM,
        )

        before = PostComment.objects.count()

        response = self.client.post(
            self.create_comment_url(),
            {"content": "Blocked platform comment"},
        )

        self.assert_json_forbidden(response)
        self.assertEqual(
            PostComment.objects.count(),
            before,
        )

    def test_community_restriction_blocks_comment_deletion(self):
        self.restrict()

        response = self.client.post(
            self.delete_comment_url(),
        )

        self.assert_json_forbidden(response)

        self.assertTrue(
            PostComment.objects.filter(
                pk=self.comment.pk,
            ).exists()
        )

    def test_restricted_user_can_view_community_feed(self):
        self.restrict()

        response = self.client.get(
            reverse("community:feed"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Original community restriction test post",
        )

    def test_restricted_user_can_view_post_detail(self):
        self.restrict()

        response = self.client.get(
            reverse(
                "community:detail",
                args=[self.post.pk],
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Original community restriction test post",
        )
        self.assertContains(
            response,
            "Original restriction test comment",
        )

    def test_restricted_author_can_open_edit_page(self):
        self.restrict()

        response = self.client.get(
            self.edit_post_url(),
        )

        self.assertEqual(response.status_code, 200)

    def test_restricted_author_can_open_delete_confirmation(self):
        self.restrict()

        response = self.client.get(
            self.delete_post_url(),
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            CommunityPost.objects.filter(
                pk=self.post.pk,
            ).exists()
        )

    def test_expired_community_restriction_allows_post(self):
        self.restrict(
            expires_at=timezone.now() - timedelta(days=1),
        )

        before = CommunityPost.objects.count()

        response = self.client.post(
            self.create_post_url(),
            {"content": "Allowed after expiration"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            CommunityPost.objects.count(),
            before + 1,
        )

    def test_revoked_community_restriction_allows_post(self):
        self.restrict(revoked=True)

        before = CommunityPost.objects.count()

        response = self.client.post(
            self.create_post_url(),
            {"content": "Allowed after revocation"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            CommunityPost.objects.count(),
            before + 1,
        )

    def test_chat_restriction_does_not_block_community(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.CHAT,
        )

        before = CommunityPost.objects.count()

        response = self.client.post(
            self.create_post_url(),
            {"content": "Allowed with chat restriction"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            CommunityPost.objects.count(),
            before + 1,
        )

    def test_projects_restriction_does_not_block_community(self):
        self.restrict(
            restriction_type=AccountRestriction.RestrictionType.PROJECTS,
        )

        response = self.client.post(
            self.like_url(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["liked"])

    def test_other_user_is_not_affected_by_restriction(self):
        self.restrict()

        self.client.force_login(self.other_user)

        response = self.client.post(
            self.create_comment_url(),
            {"content": "Allowed comment from another user"},
        )

        self.assertEqual(response.status_code, 201)

        self.assertTrue(
            PostComment.objects.filter(
                post=self.post,
                author=self.other_user,
                content="Allowed comment from another user",
            ).exists()
        )

    def test_restriction_does_not_delete_existing_content(self):
        self.restrict()

        self.assertTrue(
            CommunityPost.objects.filter(
                pk=self.post.pk,
            ).exists()
        )

        self.assertTrue(
            PostComment.objects.filter(
                pk=self.comment.pk,
            ).exists()
        )
