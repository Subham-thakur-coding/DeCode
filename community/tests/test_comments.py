
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from community.models import CommunityPost, PostComment


User = get_user_model()


class CommunityCommentTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user(
            email="comment-author@example.com",
            password="TestPassword123!",
        )

        cls.other_user = User.objects.create_user(
            email="comment-other@example.com",
            password="TestPassword123!",
        )

        cls.post = CommunityPost.objects.create(
            author=cls.author,
            content="Let's discuss Django.",
        )

        cls.hidden_post = CommunityPost.objects.create(
            author=cls.author,
            content="Hidden discussion.",
            status=CommunityPost.Status.HIDDEN,
        )

    def create_url(self, post=None):
        return reverse(
            "community:create_comment",
            args=[(post or self.post).pk],
        )

    def delete_url(self, comment):
        return reverse(
            "community:delete_comment",
            args=[comment.post_id, comment.pk],
        )

    def test_authenticated_user_can_create_comment(self):
        self.client.force_login(self.author)

        response = self.client.post(
            self.create_url(),
            {"content": "Great discussion!"},
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json()["success"])
        self.assertEqual(response.json()["comment_count"], 1)

        comment = PostComment.objects.get()
        self.assertEqual(comment.author, self.author)
        self.assertEqual(comment.post, self.post)
        self.assertEqual(comment.content, "Great discussion!")

    def test_comment_content_is_trimmed(self):
        self.client.force_login(self.author)

        response = self.client.post(
            self.create_url(),
            {"content": "  Nice project!  "},
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            PostComment.objects.get().content,
            "Nice project!",
        )

    def test_empty_comment_is_rejected(self):
        self.client.force_login(self.author)

        response = self.client.post(
            self.create_url(),
            {"content": "   "},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PostComment.objects.count(), 0)
        self.assertIn("content", response.json()["errors"])

    def test_oversized_comment_is_rejected(self):
        self.client.force_login(self.author)

        response = self.client.post(
            self.create_url(),
            {"content": "A" * 2001},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(PostComment.objects.count(), 0)

    def test_anonymous_user_cannot_comment(self):
        response = self.client.post(
            self.create_url(),
            {"content": "Anonymous comment"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(PostComment.objects.count(), 0)

    def test_get_cannot_create_comment(self):
        self.client.force_login(self.author)

        response = self.client.get(self.create_url())

        self.assertEqual(response.status_code, 405)
        self.assertEqual(PostComment.objects.count(), 0)

    def test_hidden_post_cannot_receive_comments(self):
        self.client.force_login(self.author)

        response = self.client.post(
            self.create_url(self.hidden_post),
            {"content": "Not allowed"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(PostComment.objects.count(), 0)

    def test_nonexistent_post_cannot_receive_comments(self):
        self.client.force_login(self.author)

        response = self.client.post(
            reverse("community:create_comment", args=[999999]),
            {"content": "Not allowed"},
        )

        self.assertEqual(response.status_code, 404)

    def test_comment_author_can_delete_comment(self):
        comment = PostComment.objects.create(
            post=self.post,
            author=self.author,
            content="Delete me",
        )

        self.client.force_login(self.author)

        response = self.client.post(self.delete_url(comment))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["success"])
        self.assertEqual(response.json()["comment_count"], 0)
        self.assertFalse(
            PostComment.objects.filter(pk=comment.pk).exists()
        )

    def test_other_user_cannot_delete_comment(self):
        comment = PostComment.objects.create(
            post=self.post,
            author=self.author,
            content="Protected comment",
        )

        self.client.force_login(self.other_user)

        response = self.client.post(self.delete_url(comment))

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            PostComment.objects.filter(pk=comment.pk).exists()
        )

    def test_anonymous_user_cannot_delete_comment(self):
        comment = PostComment.objects.create(
            post=self.post,
            author=self.author,
            content="Protected comment",
        )

        response = self.client.post(self.delete_url(comment))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            PostComment.objects.filter(pk=comment.pk).exists()
        )

    def test_get_cannot_delete_comment(self):
        comment = PostComment.objects.create(
            post=self.post,
            author=self.author,
            content="Protected comment",
        )

        self.client.force_login(self.author)

        response = self.client.get(self.delete_url(comment))

        self.assertEqual(response.status_code, 405)
        self.assertTrue(
            PostComment.objects.filter(pk=comment.pk).exists()
        )

    def test_hidden_post_comment_cannot_be_deleted_through_endpoint(self):
        comment = PostComment.objects.create(
            post=self.hidden_post,
            author=self.author,
            content="Hidden comment",
        )

        self.client.force_login(self.author)

        response = self.client.post(self.delete_url(comment))

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            PostComment.objects.filter(pk=comment.pk).exists()
        )

    def test_wrong_post_id_cannot_delete_comment(self):
        comment = PostComment.objects.create(
            post=self.post,
            author=self.author,
            content="Protected comment",
        )

        self.client.force_login(self.author)

        response = self.client.post(
            reverse(
                "community:delete_comment",
                args=[self.hidden_post.pk, comment.pk],
            )
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            PostComment.objects.filter(pk=comment.pk).exists()
        )

    def test_post_detail_includes_comments_and_form(self):
        comment = PostComment.objects.create(
            post=self.post,
            author=self.author,
            content="Visible discussion",
        )

        response = self.client.get(
            reverse("community:detail", args=[self.post.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(comment, response.context["comments"])
        self.assertIn("comment_form", response.context)

    def test_deleting_comment_preserves_other_comments(self):
        first = PostComment.objects.create(
            post=self.post,
            author=self.author,
            content="First comment",
        )

        second = PostComment.objects.create(
            post=self.post,
            author=self.other_user,
            content="Second comment",
        )

        self.client.force_login(self.author)

        response = self.client.post(self.delete_url(first))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["comment_count"], 1)

        self.assertFalse(
            PostComment.objects.filter(pk=first.pk).exists()
        )
        self.assertTrue(
            PostComment.objects.filter(pk=second.pk).exists()
        )
