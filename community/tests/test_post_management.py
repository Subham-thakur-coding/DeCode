
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from community.models import CommunityPost


User = get_user_model()


class CommunityPostManagementTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user(
            email="post-author@example.com",
            password="TestPassword123!",
        )

        cls.other_user = User.objects.create_user(
            email="other-developer@example.com",
            password="TestPassword123!",
        )

        cls.post = CommunityPost.objects.create(
            author=cls.author,
            content="Original community post",
        )

        cls.hidden_post = CommunityPost.objects.create(
            author=cls.author,
            content="Hidden community post",
            status=CommunityPost.Status.HIDDEN,
        )

    def test_published_post_detail_is_public(self):
        url = reverse("community:detail", args=[self.post.pk])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Original community post")

    def test_hidden_post_detail_returns_404(self):
        url = reverse("community:detail", args=[self.hidden_post.pk])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    def test_missing_post_returns_404(self):
        url = reverse("community:detail", args=[999999])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    def test_author_can_open_edit_page(self):
        self.client.force_login(self.author)

        url = reverse("community:edit", args=[self.post.pk])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Original community post")

    def test_author_can_edit_post(self):
        self.client.force_login(self.author)

        url = reverse("community:edit", args=[self.post.pk])

        response = self.client.post(
            url,
            {"content": "Updated community post"},
        )

        self.assertRedirects(
            response,
            reverse("community:detail", args=[self.post.pk]),
        )

        self.post.refresh_from_db()
        self.assertEqual(self.post.content, "Updated community post")

    def test_other_user_cannot_edit_post(self):
        self.client.force_login(self.other_user)

        url = reverse("community:edit", args=[self.post.pk])

        response = self.client.post(
            url,
            {"content": "Unauthorized change"},
        )

        self.assertEqual(response.status_code, 404)

        self.post.refresh_from_db()
        self.assertEqual(self.post.content, "Original community post")

    def test_anonymous_user_cannot_edit_post(self):
        url = reverse("community:edit", args=[self.post.pk])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 302)

    def test_invalid_edit_does_not_change_post(self):
        self.client.force_login(self.author)

        url = reverse("community:edit", args=[self.post.pk])

        response = self.client.post(
            url,
            {"content": "   "},
        )

        self.assertEqual(response.status_code, 400)

        self.post.refresh_from_db()
        self.assertEqual(self.post.content, "Original community post")

    def test_author_can_open_delete_confirmation(self):
        self.client.force_login(self.author)

        url = reverse("community:delete", args=[self.post.pk])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Delete this post?")

    def test_get_request_does_not_delete_post(self):
        self.client.force_login(self.author)

        url = reverse("community:delete", args=[self.post.pk])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            CommunityPost.objects.filter(pk=self.post.pk).exists()
        )

    def test_author_can_delete_post(self):
        self.client.force_login(self.author)

        url = reverse("community:delete", args=[self.post.pk])

        response = self.client.post(url)

        self.assertRedirects(response, reverse("community:feed"))

        self.assertFalse(
            CommunityPost.objects.filter(pk=self.post.pk).exists()
        )

    def test_other_user_cannot_delete_post(self):
        self.client.force_login(self.other_user)

        url = reverse("community:delete", args=[self.post.pk])

        response = self.client.post(url)

        self.assertEqual(response.status_code, 404)

        self.assertTrue(
            CommunityPost.objects.filter(pk=self.post.pk).exists()
        )

    def test_anonymous_user_cannot_delete_post(self):
        url = reverse("community:delete", args=[self.post.pk])

        response = self.client.post(url)

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            CommunityPost.objects.filter(pk=self.post.pk).exists()
        )

    def test_hidden_post_cannot_be_edited(self):
        self.client.force_login(self.author)

        url = reverse("community:edit", args=[self.hidden_post.pk])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)

    def test_hidden_post_cannot_be_deleted_through_public_view(self):
        self.client.force_login(self.author)

        url = reverse("community:delete", args=[self.hidden_post.pk])

        response = self.client.post(url)

        self.assertEqual(response.status_code, 404)

        self.assertTrue(
            CommunityPost.objects.filter(pk=self.hidden_post.pk).exists()
        )

    def test_feed_contains_post_detail_link(self):
        response = self.client.get(reverse("community:feed"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            reverse("community:detail", args=[self.post.pk]),
        )
