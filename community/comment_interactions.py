from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)
from django.db import transaction
from django.http import Http404

from .gif_policy import validate_gif_url
from .models import (
    CommunityPost,
    PostComment,
    CommentLike,
)
from .photo_services import require_community_photo_writer


def validate_identifier(value):

    if (
        type(value) is not int
        or not 0 < value <= 2**63 - 1
    ):

        raise Http404("Content not found.")

    return value


@transaction.atomic
def toggle_comment_like(*, user, comment_id):

    current_user = require_community_photo_writer(user)

    validate_identifier(comment_id)

    post_id = (
        PostComment.objects.filter(
            pk=comment_id,
            status=PostComment.Status.PUBLISHED,
            post__status=CommunityPost.Status.PUBLISHED,
        )
        .values_list("post_id", flat=True)
        .first()
    )

    if post_id is None:

        raise Http404("Comment not found.")

    post = (
        CommunityPost.objects.select_for_update()
        .filter(
            pk=post_id,
            status=CommunityPost.Status.PUBLISHED,
        )
        .first()
    )

    if post is None:

        raise Http404("Comment not found.")

    comment = (
        PostComment.objects.select_for_update()
        .filter(
            pk=comment_id,
            post=post,
            status=PostComment.Status.PUBLISHED,
        )
        .first()
    )

    if comment is None:

        raise Http404("Comment not found.")

    require_community_photo_writer(current_user)

    existing = CommentLike.objects.filter(
        comment=comment,
        user=current_user,
    )

    if existing.exists():

        existing.delete()

        liked = False

    else:

        CommentLike.objects.create(
            comment=comment,
            user=current_user,
        )

        liked = True

    return {
        "comment_id": comment.pk,
        "liked": liked,
        "like_count": comment.likes.count(),
    }


@transaction.atomic
def create_gif_comment(
    *,
    user,
    post_id,
    gif_url,
    content="",
):

    current_user = require_community_photo_writer(user)

    validate_identifier(post_id)

    validate_gif_url(gif_url)

    if not isinstance(content, str):

        raise ValidationError("Invalid comment text.")

    content = content.strip()

    if len(content) > 2000:

        raise ValidationError(
            "Comment text is too long."
        )

    post = (
        CommunityPost.objects.select_for_update()
        .filter(
            pk=post_id,
            status=CommunityPost.Status.PUBLISHED,
        )
        .first()
    )

    if post is None:

        raise Http404("Post not found.")

    require_community_photo_writer(current_user)

    comment = PostComment.objects.create(
        post=post,
        author=current_user,
        content=content,
        gif_url=gif_url,
        status=PostComment.Status.PUBLISHED,
    )

    return comment
