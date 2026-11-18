
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from community.models import CommunityPost, PostComment, PostLike


User = get_user_model()


class CommunityModelTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user(
            email="community-author@example.com",
            password="TestPassword123!",
        )
        cls.reader = User.objects.create_user(
            email="community-reader@example.com",
            password="TestPassword123!",
        )

    def test_create_post(self):
        post = CommunityPost.objects.create(
            author=self.author,
            content="  Building a Django project!  ",
        )
        self.assertEqual(
            post.content,
            "Building a Django project!",
        )
        self.assertEqual(
            post.status,
            CommunityPost.Status.PUBLISHED,
        )

    def test_empty_post_rejected(self):
        with self.assertRaises(ValidationError):
            CommunityPost.objects.create(
                author=self.author,
                content="   ",
            )

    def test_post_length_limit(self):
        with self.assertRaises(ValidationError):
            CommunityPost.objects.create(
                author=self.author,
                content="A" * 5001,
            )

    def test_create_comment(self):
        post = CommunityPost.objects.create(
            author=self.author,
            content="Learning Django.",
        )
        comment = PostComment.objects.create(
            post=post,
            author=self.reader,
            content="  Great project!  ",
        )
        self.assertEqual(comment.content, "Great project!")

    def test_empty_comment_rejected(self):
        post = CommunityPost.objects.create(
            author=self.author,
            content="Learning Django.",
        )
        with self.assertRaises(ValidationError):
            PostComment.objects.create(
                post=post,
                author=self.reader,
                content="  ",
            )

    def test_comment_length_limit(self):
        post = CommunityPost.objects.create(
            author=self.author,
            content="Learning Django.",
        )
        with self.assertRaises(ValidationError):
            PostComment.objects.create(
                post=post,
                author=self.reader,
                content="A" * 2001,
            )

    def test_duplicate_like_rejected(self):
        post = CommunityPost.objects.create(
            author=self.author,
            content="My first community post.",
        )
        PostLike.objects.create(
            post=post,
            user=self.reader,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PostLike.objects.create(
                    post=post,
                    user=self.reader,
                )

        self.assertEqual(post.likes.count(), 1)

    def test_different_users_can_like_same_post(self):
        post = CommunityPost.objects.create(
            author=self.author,
            content="My first community post.",
        )
        PostLike.objects.create(post=post, user=self.author)
        PostLike.objects.create(post=post, user=self.reader)

        self.assertEqual(post.likes.count(), 2)

    def test_hidden_post_status(self):
        post = CommunityPost.objects.create(
            author=self.author,
            content="A hidden post.",
            status=CommunityPost.Status.HIDDEN,
        )
        self.assertEqual(
            post.status,
            CommunityPost.Status.HIDDEN,
        )
