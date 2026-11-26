from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from community.models import (
    CommunityPost,
    PostComment,
    CommentLike,
    PostLike,
)


class CommunityCommentReadIntegrationTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        User = get_user_model()

        cls.author = User.objects.create_user(
            email="read-author@example.invalid",
            password="TestPassword123!",
        )

        cls.other = User.objects.create_user(
            email="read-other@example.invalid",
            password="TestPassword123!",
        )

        cls.post = CommunityPost.objects.create(
            author=cls.author,
            content="Community integration post",
        )

        cls.comment = PostComment.objects.create(
            post=cls.post,
            author=cls.author,
            content="Text comment",
        )

        cls.gif_comment = PostComment.objects.create(
            post=cls.post,
            author=cls.other,
            content="",
            gif_url=(
                "https://media.tenor.com/example/example.gif"
            ),
        )

        cls.hidden_comment = PostComment.objects.create(
            post=cls.post,
            author=cls.author,
            content="Hidden comment",
            status=PostComment.Status.HIDDEN,
        )

        CommentLike.objects.create(
            comment=cls.comment,
            user=cls.author,
        )

        CommentLike.objects.create(
            comment=cls.comment,
            user=cls.other,
        )

        CommentLike.objects.create(
            comment=cls.gif_comment,
            user=cls.other,
        )

        CommentLike.objects.create(
            comment=cls.hidden_comment,
            user=cls.other,
        )

        PostLike.objects.create(
            post=cls.post,
            user=cls.author,
        )

    def setUp(self):

        self.detail_url = reverse(
            "community:detail",
            args=[self.post.pk],
        )

    def get_comments(self):

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)

        return {
            comment.pk: comment
            for comment in response.context["comments"]
        }

    def test_guest_can_read_comments(self):

        comments = self.get_comments()

        self.assertIn(self.comment.pk, comments)
        self.assertIn(self.gif_comment.pk, comments)

    def test_guest_like_status_is_false(self):

        comments = self.get_comments()

        self.assertFalse(
            comments[self.comment.pk].is_liked
        )

        self.assertFalse(
            comments[self.gif_comment.pk].is_liked
        )

    def test_comment_like_counts(self):

        comments = self.get_comments()

        self.assertEqual(
            comments[self.comment.pk].like_count,
            2,
        )

        self.assertEqual(
            comments[self.gif_comment.pk].like_count,
            1,
        )

    def test_author_personalized_like_status(self):

        self.client.force_login(self.author)

        comments = self.get_comments()

        self.assertTrue(
            comments[self.comment.pk].is_liked
        )

        self.assertFalse(
            comments[self.gif_comment.pk].is_liked
        )

    def test_other_user_personalized_like_status(self):

        self.client.force_login(self.other)

        comments = self.get_comments()

        self.assertTrue(
            comments[self.comment.pk].is_liked
        )

        self.assertTrue(
            comments[self.gif_comment.pk].is_liked
        )

    def test_hidden_comment_excluded(self):

        comments = self.get_comments()

        self.assertNotIn(
            self.hidden_comment.pk,
            comments,
        )

    def test_gif_url_available_to_template(self):

        comments = self.get_comments()

        comment = comments[self.gif_comment.pk]

        self.assertEqual(comment.content, "")

        self.assertEqual(
            comment.gif_url,
            self.gif_comment.gif_url,
        )

    def test_post_like_count_preserved(self):

        response = self.client.get(self.detail_url)

        self.assertEqual(
            response.context["post"].like_count,
            1,
        )

    def test_hidden_post_remains_unavailable(self):

        CommunityPost.objects.filter(
            pk=self.post.pk
        ).update(
            status=CommunityPost.Status.HIDDEN
        )

        self.assertEqual(
            self.client.get(self.detail_url).status_code,
            404,
        )

    def test_comment_unlike_reflected_in_detail(self):

        self.client.force_login(self.other)

        url = reverse(
            "community:comment_like",
            args=[self.comment.pk],
        )

        response = self.client.post(url)

        self.assertEqual(response.status_code, 200)

        comments = self.get_comments()

        self.assertEqual(
            comments[self.comment.pk].like_count,
            1,
        )

        self.assertFalse(
            comments[self.comment.pk].is_liked
        )

    def test_detail_prefetches_photographs(self):

        response = self.client.get(self.detail_url)

        post = response.context["post"]

        self.assertIn(
            "photos",
            post._prefetched_objects_cache,
        )

        with self.assertNumQueries(0):

            self.assertEqual(
                list(post.photos.all()),
                [],
            )

    def test_feed_prefetches_photographs(self):

        response = self.client.get(
            reverse("community:feed")
        )

        self.assertEqual(response.status_code, 200)

        posts = list(response.context["posts"])

        post = next(
            item
            for item in posts
            if item.pk == self.post.pk
        )

        self.assertIn(
            "photos",
            post._prefetched_objects_cache,
        )
