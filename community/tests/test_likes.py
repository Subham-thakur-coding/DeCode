
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from community.models import CommunityPost, PostLike


User = get_user_model()


class CommunityLikeTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            email="likes-user@example.com",
            password="TestPassword123!",
        )

        cls.other_user = User.objects.create_user(
            email="likes-other@example.com",
            password="TestPassword123!",
        )

        cls.post = CommunityPost.objects.create(
            author=cls.user,
            content="Testing likes in DeCode.",
        )

        cls.hidden_post = CommunityPost.objects.create(
            author=cls.user,
            content="This post is hidden.",
            status=CommunityPost.Status.HIDDEN,
        )

    def test_authenticated_user_can_like_post(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("community:toggle_like", args=[self.post.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")

        data = response.json()

        self.assertTrue(data["success"])
        self.assertTrue(data["liked"])
        self.assertEqual(data["like_count"], 1)

        self.assertTrue(
            PostLike.objects.filter(
                post=self.post,
                user=self.user,
            ).exists()
        )

    def test_user_can_unlike_post(self):
        self.client.force_login(self.user)

        PostLike.objects.create(
            post=self.post,
            user=self.user,
        )

        response = self.client.post(
            reverse("community:toggle_like", args=[self.post.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["liked"])
        self.assertEqual(response.json()["like_count"], 0)

        self.assertFalse(
            PostLike.objects.filter(
                post=self.post,
                user=self.user,
            ).exists()
        )

    def test_repeated_requests_toggle_like(self):
        self.client.force_login(self.user)

        url = reverse(
            "community:toggle_like",
            args=[self.post.pk],
        )

        first = self.client.post(url)
        second = self.client.post(url)
        third = self.client.post(url)

        self.assertTrue(first.json()["liked"])
        self.assertFalse(second.json()["liked"])
        self.assertTrue(third.json()["liked"])

        self.assertEqual(
            PostLike.objects.filter(
                post=self.post,
                user=self.user,
            ).count(),
            1,
        )

    def test_anonymous_user_cannot_like(self):
        response = self.client.post(
            reverse("community:toggle_like", args=[self.post.pk])
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(PostLike.objects.count(), 0)

    def test_get_request_is_not_allowed(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("community:toggle_like", args=[self.post.pk])
        )

        self.assertEqual(response.status_code, 405)
        self.assertEqual(PostLike.objects.count(), 0)

    def test_hidden_post_cannot_be_liked(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("community:toggle_like", args=[self.hidden_post.pk])
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(PostLike.objects.count(), 0)

    def test_nonexistent_post_cannot_be_liked(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("community:toggle_like", args=[999999])
        )

        self.assertEqual(response.status_code, 404)

    def test_different_users_can_like_same_post(self):
        url = reverse(
            "community:toggle_like",
            args=[self.post.pk],
        )

        self.client.force_login(self.user)
        self.client.post(url)

        self.client.force_login(self.other_user)
        response = self.client.post(url)

        self.assertEqual(response.json()["like_count"], 2)

        self.assertEqual(
            PostLike.objects.filter(post=self.post).count(),
            2,
        )

    def test_unliking_does_not_remove_other_users_like(self):
        PostLike.objects.create(
            post=self.post,
            user=self.user,
        )

        PostLike.objects.create(
            post=self.post,
            user=self.other_user,
        )

        self.client.force_login(self.user)

        response = self.client.post(
            reverse("community:toggle_like", args=[self.post.pk])
        )

        self.assertEqual(response.json()["like_count"], 1)

        self.assertTrue(
            PostLike.objects.filter(
                post=self.post,
                user=self.other_user,
            ).exists()
        )

    def test_feed_loads_with_existing_likes(self):
        PostLike.objects.create(
            post=self.post,
            user=self.user,
        )

        self.client.force_login(self.user)

        response = self.client.get(
            reverse("community:feed")
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            self.post.pk,
            response.context["liked_post_ids"],
        )

    def test_post_detail_includes_like_state(self):
        PostLike.objects.create(
            post=self.post,
            user=self.user,
        )

        self.client.force_login(self.user)

        response = self.client.get(
            reverse("community:detail", args=[self.post.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_liked"])
