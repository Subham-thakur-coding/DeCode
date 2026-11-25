
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from connections.models import Connection
from connections.services import get_connection

from moderation.models import AccountRestriction
from moderation.restriction_services import (
    require_feature_access,
)

from projects.models import Project, ProjectMembership

from security.incident_handlers import handle_upload_rejection
from security.incidents import UploadIncidentSource

from .forms import DeveloperProfileForm
from .models import DeveloperProfile


def require_profile_write_access(user):
    """
    Block profile modifications for users with an active
    PLATFORM restriction.

    CHAT, COMMUNITY, and PROJECTS restrictions alone
    do not prevent profile editing.
    """
    if (
        user is None
        or not getattr(user, "is_authenticated", False)
        or not getattr(user, "is_active", False)
    ):
        raise ValidationError("An active account is required.")

    require_feature_access(
        user,
        AccountRestriction.RestrictionType.PLATFORM,
    )


@login_required
def my_profile(request):
    profile = DeveloperProfile.objects.filter(
        user=request.user
    ).first()

    if profile is None:
        try:
            require_profile_write_access(request.user)
        except ValidationError as error:
            messages.error(
                request,
                "; ".join(error.messages),
            )
            return redirect("profiles:directory")

        profile, created = DeveloperProfile.objects.get_or_create(
            user=request.user
        )

    return redirect(
        "profiles:detail",
        username=profile.username,
    )


@login_required
def edit_profile(request):
    profile = DeveloperProfile.objects.filter(
        user=request.user
    ).first()

    if profile is None:
        try:
            require_profile_write_access(request.user)
        except ValidationError as error:
            messages.error(
                request,
                "; ".join(error.messages),
            )
            return redirect("profiles:directory")

        profile, created = DeveloperProfile.objects.get_or_create(
            user=request.user
        )

    if request.method == "POST":
        try:
            require_profile_write_access(request.user)
        except ValidationError as error:
            messages.error(
                request,
                "; ".join(error.messages),
            )

            form = DeveloperProfileForm(instance=profile)

            return render(
                request,
                "profiles/edit_profile.html",
                {
                    "form": form,
                    "profile": profile,
                },
            )

        form = DeveloperProfileForm(
            request.POST,
            request.FILES,
            instance=profile,
        )

        is_valid = form.is_valid()

        handle_upload_rejection(
            request=request,
            source=UploadIncidentSource.PROFILE_AVATAR,
            result=form.avatar_security_result,
        )

        if is_valid:
            form.save()

            messages.success(
                request,
                "Your developer profile has been updated.",
            )

            return redirect(
                "profiles:detail",
                username=profile.username,
            )

    else:
        form = DeveloperProfileForm(instance=profile)

    return render(
        request,
        "profiles/edit_profile.html",
        {
            "form": form,
            "profile": profile,
        },
    )


def profile_detail(request, username):
    profile = get_object_or_404(
        DeveloperProfile.objects
        .select_related("user")
        .prefetch_related("skills"),
        username=username,
        user__is_active=True,
    )

    is_owner = (
        request.user.is_authenticated
        and request.user.pk == profile.user_id
    )

    connection = None
    connection_state = "NONE"

    if request.user.is_authenticated and not is_owner:
        connection = get_connection(
            request.user,
            profile.user,
        )

        if connection:
            if connection.status == Connection.Status.ACCEPTED:
                connection_state = "CONNECTED"

            elif connection.status == Connection.Status.PENDING:
                if connection.sender_id == request.user.pk:
                    connection_state = "SENT"
                else:
                    connection_state = "RECEIVED"

    # Fetch projects through accepted membership records.
    # This includes the project owner, whose membership is
    # automatically created when the project is created.
    memberships = (
        ProjectMembership.objects
        .filter(user=profile.user)
        .select_related("project", "project__owner")
        .prefetch_related("project__required_skills")
    )

    # Hide private projects from other profile visitors.
    if not is_owner:
        memberships = memberships.filter(
            project__is_public=True,
        )

    ongoing_projects = []
    completed_projects = []
    draft_projects = []

    for membership in memberships:
        project = membership.project

        if project.status == Project.Status.COMPLETED:
            completed_projects.append(project)

        elif project.status in (
            Project.Status.RECRUITING,
            Project.Status.IN_PROGRESS,
        ):
            ongoing_projects.append(project)

        elif is_owner and project.status == Project.Status.DRAFT:
            draft_projects.append(project)

    ongoing_projects.sort(
        key=lambda project: project.created_at,
        reverse=True,
    )

    completed_projects.sort(
        key=lambda project: (
            project.completed_at or project.created_at
        ),
        reverse=True,
    )

    draft_projects.sort(
        key=lambda project: project.created_at,
        reverse=True,
    )

    return render(
        request,
        "profiles/profile_detail.html",
        {
            "profile": profile,
            "is_owner": is_owner,
            "connection": connection,
            "connection_state": connection_state,

            # Project portfolio
            "ongoing_projects": ongoing_projects,
            "completed_projects": completed_projects,
            "draft_projects": draft_projects,

            # Project counts
            "ongoing_projects_count": len(ongoing_projects),
            "completed_projects_count": len(completed_projects),
        },
    )


def developer_directory(request):
    query = request.GET.get("q", "").strip()

    developers = (
        DeveloperProfile.objects
        .select_related("user")
        .prefetch_related("skills")
        .filter(user__is_active=True)
        .order_by("username")
    )

    if query:
        developers = developers.filter(
            Q(username__icontains=query)
            | Q(headline__icontains=query)
            | Q(location__icontains=query)
            | Q(skills__name__icontains=query)
            | Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
        ).distinct()

    page_obj = Paginator(developers, 12).get_page(
        request.GET.get("page")
    )

    entries = []
    connections_by_user = {}

    if request.user.is_authenticated:
        visible_user_ids = [
            profile.user_id
            for profile in page_obj.object_list
        ]

        connections = Connection.objects.filter(
            Q(
                sender_id=request.user.pk,
                receiver_id__in=visible_user_ids,
            )
            | Q(
                receiver_id=request.user.pk,
                sender_id__in=visible_user_ids,
            )
        )

        for connection in connections:
            other_id = (
                connection.receiver_id
                if connection.sender_id == request.user.pk
                else connection.sender_id
            )
            connections_by_user[other_id] = connection

    for profile in page_obj.object_list:
        connection = connections_by_user.get(profile.user_id)
        state = "NONE"

        if (
            request.user.is_authenticated
            and profile.user_id == request.user.pk
        ):
            state = "SELF"

        elif connection:
            if connection.status == Connection.Status.ACCEPTED:
                state = "CONNECTED"

            elif connection.status == Connection.Status.PENDING:
                state = (
                    "SENT"
                    if connection.sender_id == request.user.pk
                    else "RECEIVED"
                )

        entries.append({
            "profile": profile,
            "connection": connection,
            "state": state,
        })

    return render(
        request,
        "profiles/developer_directory.html",
        {
            "page_obj": page_obj,
            "entries": entries,
            "query": query,
        },
    )
