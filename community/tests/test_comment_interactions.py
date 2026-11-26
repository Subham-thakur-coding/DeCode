import json
import time

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse

from community.gif_policy import validate_gif_url
from community.klipy import issue_selection_token as issue_selection_token
from community.models import (
    CommunityPost,
    PostComment,
    CommentLike,
)


GIF = "https://static.klipy.com/example/example.gif"

LEGACY_GIF = "https://media.tenor.com/example/example.gif"

OTHER_GIF = "https://static.klipy.com/example/other.gif"


class CommunityCommentInteractionTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        User = get_user_model()

        cls.author = User.objects.create_user(
            email="comment-author@example.invalid",
            password="TestPassword123!",
        )

        cls.other = User.objects.create_user(
            email="comment-other@example.invalid",
            password="TestPassword123!",
        )

        cls.post = CommunityPost.objects.create(
            author=cls.author,
            content="Development post",
        )

        cls.comment = PostComment.objects.create(
            post=cls.post,
            author=cls.author,
            content="Existing comment",
        )

    def setUp(self):

        self.client.force_login(self.other)

        self.like_url = reverse(
            "community:comment_like",
            args=[self.comment.pk],
        )

        self.gif_url = reverse(
            "community:gif_comment",
            args=[self.post.pk],
        )

    def gif(self, **overrides):

        data = {
            "gif_url": GIF,
            "selection_token": issue_selection_token(
                user=self.other,
                gif_url=GIF,
            ),
        }

        data.update(overrides)

        return self.client.post(
            self.gif_url,
            data=json.dumps(data),
            content_type="application/json",
        )

    def test_like_comment(self):

        response = self.client.post(self.like_url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["liked"])
        self.assertEqual(response.json()["like_count"], 1)

    def test_unlike_comment(self):

        self.client.post(self.like_url)

        response = self.client.post(self.like_url)

        self.assertFalse(response.json()["liked"])
        self.assertEqual(response.json()["like_count"], 0)

    def test_multiple_users_like_comment(self):

        self.client.post(self.like_url)

        self.client.force_login(self.author)

        response = self.client.post(self.like_url)

        self.assertEqual(response.json()["like_count"], 2)

    def test_database_prevents_duplicate_likes(self):

        CommentLike.objects.create(
            comment=self.comment,
            user=self.other,
        )

        with self.assertRaises(IntegrityError):

            with transaction.atomic():

                CommentLike.objects.create(
                    comment=self.comment,
                    user=self.other,
                )

    def test_anonymous_like_rejected(self):

        self.client.logout()

        self.assertEqual(
            self.client.post(self.like_url).status_code,
            401,
        )

    def test_hidden_comment_like_rejected(self):

        PostComment.objects.filter(
            pk=self.comment.pk
        ).update(
            status=PostComment.Status.HIDDEN
        )

        self.assertEqual(
            self.client.post(self.like_url).status_code,
            404,
        )

    def test_hidden_post_like_rejected(self):

        CommunityPost.objects.filter(
            pk=self.post.pk
        ).update(
            status=CommunityPost.Status.HIDDEN
        )

        self.assertEqual(
            self.client.post(self.like_url).status_code,
            404,
        )

    def test_like_get_rejected(self):

        self.assertEqual(
            self.client.get(self.like_url).status_code,
            405,
        )

    def test_like_csrf_required(self):

        client = Client(enforce_csrf_checks=True)

        client.force_login(self.other)

        self.assertEqual(
            client.post(self.like_url).status_code,
            403,
        )

    @patch(
        "community.photo_services.is_feature_restricted",
        return_value=True,
    )
    def test_restricted_like_rejected(self, restriction):

        self.assertEqual(
            self.client.post(self.like_url).status_code,
            403,
        )

    def test_comment_deletion_cascades_likes(self):

        self.client.post(self.like_url)

        self.comment.delete()

        self.assertFalse(CommentLike.objects.exists())

    def test_gif_only_comment(self):

        response = self.gif()

        self.assertEqual(response.status_code, 201)

        comment = PostComment.objects.get(
            pk=response.json()["comment"]["id"]
        )

        self.assertEqual(comment.content, "")
        self.assertEqual(comment.gif_url, GIF)
        self.assertEqual(comment.author_id, self.other.pk)

    def test_text_and_gif_comment(self):

        response = self.gif(content="Excellent work!")

        self.assertEqual(response.status_code, 201)

        self.assertEqual(
            response.json()["comment"]["content"],
            "Excellent work!",
        )

    def test_gif_comment_can_be_liked(self):

        response = self.gif()

        comment_id = response.json()["comment"]["id"]

        url = reverse(
            "community:comment_like",
            args=[comment_id],
        )

        self.assertTrue(
            self.client.post(url).json()["liked"]
        )

    def test_unapproved_gif_host_rejected(self):

        response = self.gif(
            gif_url="https://example.invalid/image.gif"
        )

        self.assertEqual(response.status_code, 400)

    def test_gif_url_security_policy(self):

        invalid_urls = [
            "http://media.tenor.com/image.gif",
            "https://media.tenor.com.evil.invalid/image.gif",
            "https://media.tenor.com@evil.invalid/image.gif",
            "https://media.tenor.com:443/image.gif",
            "https://media.tenor.com/image.svg",
            "https://media.tenor.com/image.gif?redirect=1",
            "https://media.tenor.com/image.gif#fragment",
            "https://media.tenor.com/../image.gif",
            "javascript:alert(1)",
            "data:image/gif;base64,AAAA",
            "",
            None,
        ]

        for value in invalid_urls:

            with self.subTest(value=value):

                with self.assertRaises(ValidationError):

                    validate_gif_url(value)

        self.assertEqual(validate_gif_url(GIF), GIF)

        self.assertEqual(
            validate_gif_url(LEGACY_GIF),
            LEGACY_GIF,
        )

    def test_gif_url_required(self):

        self.assertEqual(
            self.gif(gif_url="").status_code,
            400,
        )

    def test_oversized_comment_rejected(self):

        self.assertEqual(
            self.gif(content="A" * 2001).status_code,
            400,
        )

    def test_hidden_post_gif_rejected(self):

        CommunityPost.objects.filter(
            pk=self.post.pk
        ).update(
            status=CommunityPost.Status.HIDDEN
        )

        self.assertEqual(
            self.gif().status_code,
            404,
        )

    def test_anonymous_gif_rejected(self):

        self.client.logout()

        self.assertEqual(
            self.gif().status_code,
            401,
        )

    @patch(
        "community.photo_services.is_feature_restricted",
        return_value=True,
    )
    def test_restricted_gif_rejected(self, restriction):

        self.assertEqual(
            self.gif().status_code,
            403,
        )

    def test_gif_csrf_required(self):

        client = Client(enforce_csrf_checks=True)

        client.force_login(self.other)

        response = client.post(
            self.gif_url,
            data=json.dumps({
                "gif_url": GIF,
                "selection_token": issue_selection_token(
                    user=self.other,
                    gif_url=GIF,
                ),
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)

    def test_invalid_json_rejected(self):

        response = self.client.post(
            self.gif_url,
            data="{",
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

    def test_author_override_rejected(self):

        response = self.gif(author_id=self.author.pk)

        self.assertEqual(response.status_code, 400)

    def test_empty_comment_model_rejected(self):

        with self.assertRaises(ValidationError):

            PostComment.objects.create(
                post=self.post,
                author=self.author,
                content="",
                gif_url="",
            )

    def test_existing_text_comment_preserved(self):

        self.comment.refresh_from_db()

        self.assertEqual(
            self.comment.content,
            "Existing comment",
        )

        self.assertEqual(self.comment.gif_url, "")

    def test_gif_comment_get_rejected(self):

        self.assertEqual(
            self.client.get(self.gif_url).status_code,
            405,
        )

    def test_invalid_content_type_rejected(self):

        response = self.client.post(
            self.gif_url,
            {"gif_url": GIF},
        )

        self.assertEqual(response.status_code, 400)

    def assert_gif_rejected(self, response, before):
        self.assertEqual(response.status_code, 400)

        self.assertEqual(
            PostComment.objects.count(),
            before,
        )

    def test_missing_selection_token_rejected(self):
        before = PostComment.objects.count()

        response = self.client.post(
            self.gif_url,
            data=json.dumps({"gif_url": GIF}),
            content_type="application/json",
        )

        self.assert_gif_rejected(response, before)

    def test_empty_selection_token_rejected(self):
        before = PostComment.objects.count()

        response = self.gif(selection_token="")

        self.assert_gif_rejected(response, before)

    def test_forged_selection_token_rejected(self):
        before = PostComment.objects.count()

        response = self.gif(
            selection_token="forged.invalid.token"
        )

        self.assert_gif_rejected(response, before)

    def test_other_users_selection_token_rejected(self):
        before = PostComment.objects.count()

        token = issue_selection_token(
            user=self.author,
            gif_url=GIF,
        )

        response = self.gif(selection_token=token)

        self.assert_gif_rejected(response, before)

    def test_selection_token_url_mismatch_rejected(self):
        before = PostComment.objects.count()

        response = self.gif(gif_url=OTHER_GIF)

        self.assert_gif_rejected(response, before)

    def test_expired_selection_token_rejected(self):
        before = PostComment.objects.count()

        old_timestamp = time.time() - 901

        with patch(
            "django.core.signing.time.time",
            return_value=old_timestamp,
        ):
            token = issue_selection_token(
                user=self.other,
                gif_url=GIF,
            )

        response = self.gif(selection_token=token)

        self.assert_gif_rejected(response, before)

    def test_legacy_gif_remains_readable(self):
        comment = PostComment.objects.create(
            post=self.post,
            author=self.author,
            content="Existing GIF comment",
            gif_url=LEGACY_GIF,
        )

        comment.refresh_from_db()

        self.assertEqual(
            comment.gif_url,
            LEGACY_GIF,
        )

        response = self.client.get(
            reverse(
                "community:detail",
                args=[self.post.pk],
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, LEGACY_GIF)
