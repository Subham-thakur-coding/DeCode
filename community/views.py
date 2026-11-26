from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import (
    HttpResponse,
    HttpResponseNotAllowed,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from moderation.models import AccountRestriction
from moderation.restriction_services import is_feature_restricted

from .forms import CommunityPostForm, PostCommentForm
from .models import CommunityPost, PostComment, PostLike


COMMUNITY_RESTRICTION_MESSAGE = (
    "Your account is currently restricted from performing "
    "this action."
)


def community_write_restricted(user):
    """
    A PLATFORM restriction also blocks Community writes.

    COMMUNITY-only restrictions do not remove read access.
    """
    return is_feature_restricted(
        user,
        AccountRestriction.RestrictionType.COMMUNITY,
    )


def community_restriction_response(*, json_response=False):
    """
    Return an explicit HTTP 403 response without modifying
    the requested Community resource.
    """
    if json_response:
        return JsonResponse(
            {
                "success": False,
                "error": COMMUNITY_RESTRICTION_MESSAGE,
            },
            status=403,
        )

    return HttpResponse(
        COMMUNITY_RESTRICTION_MESSAGE,
        status=403,
        content_type="text/plain; charset=utf-8",
    )


def published_posts():
    return (CommunityPost.objects
        .filter(status=CommunityPost.Status.PUBLISHED)
        .select_related("author", "author__developer_profile")
        .annotate(
            like_count=Count("likes", distinct=True),
            comment_count=Count(
                "comments",
                filter=Q(
                    comments__status=PostComment.Status.PUBLISHED
                ),
                distinct=True,
            ),
        )
        .order_by("-created_at", "-id")).prefetch_related("photos")


def community_feed(request):
    paginator = Paginator(published_posts(), 10)
    page_obj = paginator.get_page(request.GET.get("page"))

    liked_post_ids = set()

    if request.user.is_authenticated:
        liked_post_ids = set(
            PostLike.objects.filter(
                user=request.user,
                post_id__in=[
                    post.pk for post in page_obj.object_list
                ],
            ).values_list("post_id", flat=True)
        )

    return render(
        request,
        "community/feed.html",
        {
            "page_obj": page_obj,
            "posts": page_obj.object_list,
            "post_form": CommunityPostForm(),
            "liked_post_ids": liked_post_ids,
        },
    )


@transaction.non_atomic_requests
@login_required
def create_post(request):
    from django.core.exceptions import (
        PermissionDenied,
        ValidationError,
    )

    from media_security.exceptions import (
        MediaSecurityError,
        MediaStorageError,
    )
    from media_security.quotas import MediaQuotaError

    from .forms import CommunityPostCreationForm
    from .post_services import create_community_post

    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    if community_write_restricted(request.user):
        return community_restriction_response()

    uploads = request.FILES.getlist("photos")

    form = CommunityPostCreationForm(
        request.POST,
        uploads=uploads,
    )

    status = 400

    if set(request.FILES.keys()) - {"photos"}:
        form.is_valid()
        form.add_error(
            "content",
            "Unexpected upload field.",
        )

    elif form.is_valid():
        try:
            create_community_post(
                user=request.user,
                content=form.cleaned_data["content"],
                uploads=uploads,
            )

        except PermissionDenied:
            return community_restriction_response()

        except MediaQuotaError:
            status = 429
            form.add_error(
                "content",
                "Your media upload limit has been reached.",
            )

        except MediaStorageError:
            status = 503
            form.add_error(
                "content",
                "Photo storage is temporarily unavailable. Please try again later.",
            )

        except (ValidationError, MediaSecurityError):
            form.add_error(
                "content",
                "The post or photographs could not be validated.",
            )

        else:
            return redirect("community:feed")

    paginator = Paginator(published_posts(), 10)
    page_obj = paginator.get_page(1)

    liked_post_ids = set(
        PostLike.objects.filter(
            user=request.user,
            post_id__in=[
                post.pk for post in page_obj.object_list
            ],
        ).values_list("post_id", flat=True)
    )

    response = render(
        request,
        "community/feed.html",
        {
            "page_obj": page_obj,
            "posts": page_obj.object_list,
            "post_form": form,
            "liked_post_ids": liked_post_ids,
        },
        status=status,
    )

    response["Cache-Control"] = "private, no-store"

    return response


def post_detail(request, pk):

    from django.db.models import (
        BooleanField,
        Exists,
        OuterRef,
        Value,
    )

    from .models import CommentLike

    post = get_object_or_404(
        published_posts(),
        pk=pk,
    )

    is_liked = False

    if request.user.is_authenticated:

        is_liked = PostLike.objects.filter(
            post=post,
            user=request.user,
        ).exists()

    comments = (
        PostComment.objects
        .filter(
            post=post,
            status=PostComment.Status.PUBLISHED,
        )
        .select_related(
            "author",
            "author__developer_profile",
        )
        .annotate(
            like_count=Count("likes", distinct=True)
        )
        .order_by("created_at", "id")
    )

    if request.user.is_authenticated:

        comments = comments.annotate(
            is_liked=Exists(
                CommentLike.objects.filter(
                    comment_id=OuterRef("pk"),
                    user_id=request.user.pk,
                )
            )
        )

    else:

        comments = comments.annotate(
            is_liked=Value(
                False,
                output_field=BooleanField(),
            )
        )

    return render(
        request,
        "community/post_detail.html",
        {
            "post": post,
            "is_liked": is_liked,
            "comments": comments,
            "comment_form": PostCommentForm(),
        },
    )


@transaction.non_atomic_requests
@login_required
def edit_post(request, pk):

    from django.core.exceptions import (
        PermissionDenied,
        ValidationError,
    )
    from django.utils.dateparse import parse_datetime

    from media_security.exceptions import (
        MediaSecurityError,
        MediaStorageError,
    )
    from media_security.quotas import MediaQuotaError

    from .forms import CommunityPostCreationForm
    from .post_editing import edit_community_post

    post = get_object_or_404(
        CommunityPost,
        pk=pk,
        author=request.user,
        status=CommunityPost.Status.PUBLISHED,
    )

    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(["GET", "POST"])

    photos = list(
        post.photos.order_by("position", "pk")
    )

    photo_ids = [photo.pk for photo in photos]

    context = {
        "post": post,
        "photos": photos,
        "edit_revision": post.updated_at.isoformat(),
        "edit_photo_ids": photo_ids,
    }

    if request.method == "GET":

        context["form"] = CommunityPostCreationForm(
            initial={"content": post.content},
            uploads=photos,
        )

        response = render(
            request,
            "community/post_edit.html",
            context,
        )

        response["Cache-Control"] = "private, no-store"

        return response

    if community_write_restricted(request.user):
        return community_restriction_response()

    uploads = request.FILES.getlist("photos")

    form = CommunityPostCreationForm(
        request.POST,
        uploads=uploads,
    )

    context["form"] = form

    status = 400

    def parse_ids(name):

        values = request.POST.getlist(name)

        if len(values) > 4:
            raise ValidationError("Too many photograph IDs.")

        result = []

        for value in values:

            if (
                not value.isascii()
                or not value.isdigit()
                or len(value) > 19
            ):
                raise ValidationError("Invalid photograph ID.")

            number = int(value)

            if not 0 < number <= 2**63 - 1:
                raise ValidationError("Invalid photograph ID.")

            result.append(number)

        return result

    try:

        if set(request.FILES.keys()) - {"photos"}:
            raise ValidationError("Unexpected upload field.")

        media_request = (
            bool(uploads)
            or bool(photos)
            or "media_edit" in request.POST
            or "edit_revision" in request.POST
            or "retained_photo_ids" in request.POST
            or "expected_photo_ids" in request.POST
        )

        if media_request:

            if request.POST.getlist("media_edit") != ["1"]:
                raise ValidationError(
                    "Reload the photograph editing form."
                )

            revisions = request.POST.getlist("edit_revision")

            if len(revisions) != 1 or len(revisions[0]) > 64:
                raise ValidationError("Invalid post revision.")

            try:
                revision = parse_datetime(revisions[0])
            except (ValueError, OverflowError):
                raise ValidationError("Invalid post revision.")

            if revision is None:
                raise ValidationError("Invalid post revision.")

            expected_ids = parse_ids("expected_photo_ids")
            retained_ids = parse_ids("retained_photo_ids")

        else:

            # Compatibility with the existing text-only form.
            revision = post.updated_at
            expected_ids = photo_ids
            retained_ids = photo_ids

        # Retained photographs count as content.
        form = CommunityPostCreationForm(
            request.POST,
            uploads=[
                *uploads,
                *[
                    photo
                    for photo in photos
                    if photo.pk in retained_ids
                ],
            ],
        )

        context["form"] = form

        if form.is_valid():

            edit_community_post(
                user=request.user,
                post_id=post.pk,
                content=form.cleaned_data["content"],
                retained_photo_ids=retained_ids,
                expected_updated_at=revision,
                expected_photo_ids=expected_ids,
                uploads=uploads,
            )

            return redirect(
                "community:detail",
                pk=post.pk,
            )

    except PermissionDenied:

        return community_restriction_response()

    except MediaQuotaError:

        status = 429

        form.add_error(
            "content",
            "Your media upload limit has been reached.",
        )

    except MediaStorageError:

        status = 503

        form.add_error(
            "content",
            "Photo storage is temporarily unavailable.",
        )

    except (ValidationError, MediaSecurityError):

        form.add_error(
            "content",
            "The edit could not be validated. Reload the post and try again.",
        )

    response = render(
        request,
        "community/post_edit.html",
        context,
        status=status,
    )

    response["Cache-Control"] = "private, no-store"

    return response


@login_required
def delete_post(request, pk):

    from django.core.exceptions import (
        PermissionDenied,
        ValidationError,
    )

    from .post_deletion import delete_community_post

    post = get_object_or_404(
        CommunityPost,
        pk=pk,
        author=request.user,
        status=CommunityPost.Status.PUBLISHED,
    )

    if request.method == "GET":

        return render(
            request,
            "community/post_delete.html",
            {"post": post},
        )

    if request.method != "POST":
        return HttpResponseNotAllowed(["GET", "POST"])

    if community_write_restricted(request.user):
        return community_restriction_response()

    try:

        delete_community_post(
            user=request.user,
            post_id=post.pk,
        )

    except PermissionDenied:

        return community_restriction_response()

    except ValidationError:

        return HttpResponse(
            "The post could not be deleted safely. Please try again later.",
            status=409,
            content_type="text/plain; charset=utf-8",
        )

    return redirect("community:feed")


@login_required
@require_POST
def toggle_post_like(request, pk):
    post = get_object_or_404(
        CommunityPost,
        pk=pk,
        status=CommunityPost.Status.PUBLISHED,
    )

    with transaction.atomic():
        if community_write_restricted(request.user):
            return community_restriction_response(
                json_response=True,
            )

        existing_like = PostLike.objects.filter(
            post=post,
            user=request.user,
        ).first()

        if existing_like:
            existing_like.delete()
            liked = False
        else:
            PostLike.objects.get_or_create(
                post=post,
                user=request.user,
            )
            liked = True

        like_count = PostLike.objects.filter(
            post=post,
        ).count()

    return JsonResponse(
        {
            "success": True,
            "post_id": post.pk,
            "liked": liked,
            "like_count": like_count,
        }
    )


@login_required
@require_POST
def create_comment(request, pk):
    post = get_object_or_404(
        CommunityPost,
        pk=pk,
        status=CommunityPost.Status.PUBLISHED,
    )

    if community_write_restricted(request.user):
        return community_restriction_response(
            json_response=True,
        )

    form = PostCommentForm(request.POST)

    if not form.is_valid():
        return JsonResponse(
            {
                "success": False,
                "errors": form.errors.get_json_data(),
            },
            status=400,
        )

    comment = form.save(commit=False)
    comment.post = post
    comment.author = request.user
    comment.status = PostComment.Status.PUBLISHED
    comment.save()

    profile = getattr(request.user, "developer_profile", None)

    return JsonResponse(
        {
            "success": True,
            "comment": {
                "id": comment.pk,
                "content": comment.content,
                "author_name": (
                    request.user.full_name
                    or (profile.username if profile else "")
                    or request.user.email
                ),
                "author_username": (
                    profile.username if profile else ""
                ),
                "created_at": comment.created_at.isoformat(),
                "can_delete": True,
            },
            "comment_count": PostComment.objects.filter(
                post=post,
                status=PostComment.Status.PUBLISHED,
            ).count(),
        },
        status=201,
    )


@login_required
@require_POST
def delete_comment(request, pk, comment_id):
    comment = get_object_or_404(
        PostComment,
        pk=comment_id,
        post_id=pk,
        post__status=CommunityPost.Status.PUBLISHED,
        status=PostComment.Status.PUBLISHED,
        author=request.user,
    )

    if community_write_restricted(request.user):
        return community_restriction_response(
            json_response=True,
        )

    post_id = comment.post_id
    comment.delete()

    return JsonResponse(
        {
            "success": True,
            "deleted_comment_id": comment_id,
            "comment_count": PostComment.objects.filter(
                post_id=post_id,
                status=PostComment.Status.PUBLISHED,
            ).count(),
        }
    )


def photo_preview(request, photo_id):

    from django.http import Http404

    from media_security.exceptions import (
        MediaSecurityError,
        MediaStorageError,
    )

    from .photo_access import authorize_public_photo

    if request.method != "GET":

        response = HttpResponseNotAllowed(["GET"])

    else:

        try:

            result = authorize_public_photo(
                photo_id=photo_id
            )

            response = JsonResponse(
                {"success": True, **result}
            )

        except Http404:

            response = JsonResponse(
                {
                    "success": False,
                    "error": "Photograph not found.",
                },
                status=404,
            )

        except (MediaStorageError, MediaSecurityError):

            response = JsonResponse(
                {
                    "success": False,
                    "error": "Photograph temporarily unavailable.",
                },
                status=503,
            )

    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"

    return response
