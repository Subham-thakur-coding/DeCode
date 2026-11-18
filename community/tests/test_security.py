
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from community.models import CommunityPost, PostComment, PostLike


User = get_user_model()


class CommunitySecurityTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user(
            email="security-author@example.com",
            password="TestPassword123!",
        )

        cls.other_user = User.objects.create_user(
            email="security-other@example.com",
            password="TestPassword123!",
        )

        cls.post = CommunityPost.objects.create(
            author=cls.author,
            content="Community security test post.",
        )

        cls.comment = PostComment.objects.create(
            post=cls.post,
            author=cls.author,
            content="Community security test comment.",
        )

    def test_guest_can_read_public_post(self):
        response = self.client.get(
            reverse("community:detail", args=[self.post.pk])
        )
        self.assertEqual(response.status_code, 200)

    def test_guest_cannot_create_comment(self):
        response = self.client.post(
            reverse("community:create_comment", args=[self.post.pk]),
            {"content": "Unauthorized comment"},
        )
        self.assertEqual(response.status_code, 302)

    def test_guest_cannot_like_post(self):
        response = self.client.post(
            reverse("community:toggle_like", args=[self.post.pk])
        )
        self.assertEqual(response.status_code, 302)

    def test_other_user_cannot_edit_post(self):
        self.client.force_login(self.other_user)

        response = self.client.post(
            reverse("community:edit", args=[self.post.pk]),
            {"content": "Unauthorized edit"},
        )

        self.assertEqual(response.status_code, 404)
        self.post.refresh_from_db()
        self.assertEqual(
            self.post.content,
            "Community security test post.",
        )

    def test_other_user_cannot_delete_post(self):
        self.client.force_login(self.other_user)

        response = self.client.post(
            reverse("community:delete", args=[self.post.pk])
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            CommunityPost.objects.filter(pk=self.post.pk).exists()
        )

    def test_other_user_cannot_delete_comment(self):
        self.client.force_login(self.other_user)

        response = self.client.post(
            reverse(
                "community:delete_comment",
                args=[self.post.pk, self.comment.pk],
            )
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            PostComment.objects.filter(pk=self.comment.pk).exists()
        )

    def test_like_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.author)

        response = client.post(
            reverse("community:toggle_like", args=[self.post.pk])
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(PostLike.objects.count(), 0)

    def test_comment_creation_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.author)

        response = client.post(
            reverse("community:create_comment", args=[self.post.pk]),
            {"content": "CSRF bypass attempt"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            PostComment.objects.filter(post=self.post).count(),
            1,
        )

    def test_comment_deletion_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.author)

        response = client.post(
            reverse(
                "community:delete_comment",
                args=[self.post.pk, self.comment.pk],
            )
        )

        self.assertEqual(response.status_code, 403)
        self.assertTrue(
            PostComment.objects.filter(pk=self.comment.pk).exists()
        )

    def test_valid_csrf_token_allows_comment_creation(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.author)

        response = client.get(
            reverse("community:detail", args=[self.post.pk])
        )

        self.assertEqual(response.status_code, 200)

        csrf_token = client.cookies["csrftoken"].value

        response = client.post(
            reverse("community:create_comment", args=[self.post.pk]),
            {"content": "Valid CSRF comment"},
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            PostComment.objects.filter(post=self.post).count(),
            2,
        )
