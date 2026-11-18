
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count
from django.http import HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import CommunityPostForm, PostCommentForm
from .models import CommunityPost, PostComment, PostLike


def published_posts():
    return (
        CommunityPost.objects
        .filter(status=CommunityPost.Status.PUBLISHED)
        .select_related("author", "author__developer_profile")
        .annotate(
            like_count=Count("likes", distinct=True),
            comment_count=Count("comments", distinct=True),
        )
        .order_by("-created_at", "-id")
    )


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


@login_required
def create_post(request):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    form = CommunityPostForm(request.POST)

    if form.is_valid():
        post = form.save(commit=False)
        post.author = request.user
        post.status = CommunityPost.Status.PUBLISHED
        post.save()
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

    return render(
        request,
        "community/feed.html",
        {
            "page_obj": page_obj,
            "posts": page_obj.object_list,
            "post_form": form,
            "liked_post_ids": liked_post_ids,
        },
        status=400,
    )


def post_detail(request, pk):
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
        .filter(post=post)
        .select_related("author", "author__developer_profile")
        .order_by("created_at", "id")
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


@login_required
def edit_post(request, pk):
    post = get_object_or_404(
        CommunityPost,
        pk=pk,
        author=request.user,
        status=CommunityPost.Status.PUBLISHED,
    )

    if request.method == "POST":
        form = CommunityPostForm(request.POST, instance=post)

        if form.is_valid():
            form.save()
            return redirect("community:detail", pk=post.pk)

        return render(
            request,
            "community/post_edit.html",
            {"post": post, "form": form},
            status=400,
        )

    form = CommunityPostForm(instance=post)

    return render(
        request,
        "community/post_edit.html",
        {"post": post, "form": form},
    )


@login_required
def delete_post(request, pk):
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

    post.delete()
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
                post=post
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
        author=request.user,
    )

    post_id = comment.post_id
    comment.delete()

    return JsonResponse(
        {
            "success": True,
            "deleted_comment_id": comment_id,
            "comment_count": PostComment.objects.filter(
                post_id=post_id
            ).count(),
        }
    )
