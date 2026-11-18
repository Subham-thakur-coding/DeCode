
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from community.models import CommunityPost
from profiles.models import DeveloperProfile


User = get_user_model()


class CommunityFeedTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            email="feed-author@example.com",
            password="TestPassword123!",
        )

        cls.profile, _ = DeveloperProfile.objects.get_or_create(
            user=cls.user,
        )

        cls.profile.username = "feed-author"
        cls.profile.save()

        cls.feed_url = reverse("community:feed")
        cls.create_url = reverse("community:create")

    def test_feed_is_public(self):
        response = self.client.get(self.feed_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "community/feed.html")

    def test_published_post_visible(self):
        CommunityPost.objects.create(
            author=self.user,
            content="My published community post.",
        )

        response = self.client.get(self.feed_url)

        self.assertContains(
            response,
            "My published community post.",
        )

    def test_hidden_post_not_visible(self):
        CommunityPost.objects.create(
            author=self.user,
            content="This must remain hidden.",
            status=CommunityPost.Status.HIDDEN,
        )

        response = self.client.get(self.feed_url)

        self.assertNotContains(
            response,
            "This must remain hidden.",
        )

    def test_profile_link_visible(self):
        CommunityPost.objects.create(
            author=self.user,
            content="Profile link test.",
        )

        response = self.client.get(self.feed_url)

        self.assertContains(
            response,
            reverse(
                "profiles:detail",
                kwargs={"username": "feed-author"},
            ),
        )

    def test_anonymous_user_cannot_create_post(self):
        response = self.client.post(
            self.create_url,
            {"content": "Anonymous post."},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(CommunityPost.objects.count(), 0)

    def test_authenticated_user_can_create_post(self):
        self.client.force_login(self.user)

        response = self.client.post(
            self.create_url,
            {"content": "My new DeCode post."},
        )

        self.assertRedirects(response, self.feed_url)

        post = CommunityPost.objects.get(
            content="My new DeCode post."
        )

        self.assertEqual(post.author, self.user)

    def test_empty_post_rejected(self):
        self.client.force_login(self.user)

        response = self.client.post(
            self.create_url,
            {"content": "   "},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(CommunityPost.objects.count(), 0)

    def test_oversized_post_rejected(self):
        self.client.force_login(self.user)

        response = self.client.post(
            self.create_url,
            {"content": "A" * 5001},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(CommunityPost.objects.count(), 0)

    def test_get_create_endpoint_not_allowed(self):
        self.client.force_login(self.user)

        response = self.client.get(self.create_url)

        self.assertEqual(response.status_code, 405)

    def test_feed_pagination(self):
        CommunityPost.objects.bulk_create(
            [
                CommunityPost(
                    author=self.user,
                    content=f"Community post number {number}",
                )
                for number in range(12)
            ]
        )

        first_page = self.client.get(self.feed_url)
        second_page = self.client.get(
            self.feed_url,
            {"page": 2},
        )

        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(second_page.status_code, 200)

        self.assertEqual(len(first_page.context["posts"]), 10)
        self.assertEqual(len(second_page.context["posts"]), 2)

    def test_post_author_without_profile(self):
        user_without_profile = User.objects.create_user(
            email="no-profile@example.com",
            password="TestPassword123!",
        )

        CommunityPost.objects.create(
            author=user_without_profile,
            content="A post without a developer profile.",
        )

        response = self.client.get(self.feed_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "A post without a developer profile.",
        )
