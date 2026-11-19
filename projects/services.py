import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.urls import reverse

from moderation.models import AccountRestriction
from moderation.restriction_services import require_feature_access

from notifications.models import Notification
from notifications.services import create_notification

from .models import (
    Project,
    ProjectApplication,
    ProjectMembership,
    ProjectRole,
)


def require_authenticated_user(user):
    if not user or not user.is_authenticated or not user.is_active:
        raise PermissionDenied("An active account is required.")


def require_project_write_access(user):
    require_authenticated_user(user)
    require_feature_access(
        user,
        AccountRestriction.RestrictionType.PROJECTS,
    )


def require_project_owner(project, user):
    require_authenticated_user(user)

    if project.owner_id != user.pk:
        raise PermissionDenied(
            "Only the project owner can perform this action."
        )


def require_project_member(project, user):
    require_authenticated_user(user)

    if not ProjectMembership.objects.filter(
        project=project,
        user=user,
    ).exists():
        raise PermissionDenied(
            "You are not a member of this project."
        )


def _schedule_application_notification(*, recipient, actor, notification_type,
                                       title, message, target_url, event_key):
    """Publish only after a successful commit, with idempotent event keys."""
    recipient_id = recipient.pk
    actor_id = actor.pk

    def notify():
        from django.contrib.auth import get_user_model
        User = get_user_model()
        recipient_user = User.objects.filter(pk=recipient_id, is_active=True).first()
        actor_user = User.objects.filter(pk=actor_id, is_active=True).first()
        if recipient_user is None or actor_user is None:
            return
        create_notification(
            recipient=recipient_user,
            actor=actor_user,
            notification_type=notification_type,
            title=title,
            message=message,
            target_url=target_url,
            event_key=event_key,
        )

    transaction.on_commit(notify)


def _schedule_repository_notifications(*, project, actor, event):
    """Notify current active collaborators after a committed repository change."""
    project_id = project.pk
    actor_id = actor.pk
    event_id = uuid.uuid4().hex

    def notify():
        current_project = Project.objects.filter(
            pk=project_id,
            is_public=True,
            status__in=(Project.Status.RECRUITING, Project.Status.IN_PROGRESS),
        ).first()
        if current_project is None:
            return

        User = get_user_model()
        current_actor = User.objects.filter(pk=actor_id, is_active=True).first()
        if current_actor is None or current_project.owner_id != actor_id:
            return

        recipient_ids = ProjectMembership.objects.filter(
            project_id=project_id,
            membership_role=ProjectMembership.MembershipRole.MEMBER,
            user__is_active=True,
        ).exclude(user_id=actor_id).values_list("user_id", flat=True)

        target_url = reverse(
            "projects:detail", kwargs={"slug": current_project.slug}
        )
        titles = {
            "linked": "GitHub repository linked",
            "changed": "GitHub repository updated",
            "unlinked": "GitHub repository unlinked",
        }
        for recipient in User.objects.filter(pk__in=recipient_ids, is_active=True):
            # Membership may have changed since the original update.
            if not ProjectMembership.objects.filter(
                project_id=project_id,
                user_id=recipient.pk,
                membership_role=ProjectMembership.MembershipRole.MEMBER,
            ).exists():
                continue
            create_notification(
                recipient=recipient,
                actor=current_actor,
                notification_type=Notification.Type.GITHUB_ACTIVITY,
                title=titles[event],
                message=f"GitHub repository {event} for project {current_project.title}."[:1000],
                target_url=target_url,
                event_key=f"github:repository:{event_id}:recipient:{recipient.pk}",
            )

    transaction.on_commit(notify)


def _display_name(user):
    name = getattr(user, "full_name", "")
    return name.strip() if isinstance(name, str) and name.strip() else user.email


@transaction.atomic
def create_project(
    *,
    owner,
    title,
    summary,
    description,
    goals="",
    repository_url="",
    demo_url="",
    is_public=True,
):
    require_project_write_access(owner)
    require_authenticated_user(owner)

    project = Project(
        owner=owner,
        title=title,
        summary=summary,
        description=description,
        goals=goals,
        repository_url=repository_url,
        demo_url=demo_url,
        is_public=is_public,
        status=Project.Status.DRAFT,
    )

    # The slug is generated by Project.save(), so validate the other
    # fields first, then validate the generated slug after saving.
    # The surrounding transaction rolls back if validation fails.
    project.full_clean(exclude=["slug"])
    project.save()
    project.full_clean()

    # The post_save signal normally creates this membership.
    # get_or_create also protects against a missing signal.
    ProjectMembership.objects.get_or_create(
        project=project,
        user=owner,
        defaults={
            "membership_role": ProjectMembership.MembershipRole.OWNER,
        },
    )

    return project


@transaction.atomic
def update_project(*, project, user, **changes):
    require_project_write_access(user)
    locked_project = Project.objects.select_for_update().get(
        pk=project.pk
    )

    require_project_owner(locked_project, user)

    if locked_project.status in (
        Project.Status.COMPLETED,
        Project.Status.CANCELLED,
    ):
        raise ValidationError(
            "Completed or cancelled projects cannot be edited."
        )

    allowed_fields = {
        "title",
        "summary",
        "description",
        "goals",
        "repository_url",
        "demo_url",
        "is_public",
    }

    unknown_fields = set(changes) - allowed_fields

    if unknown_fields:
        raise ValidationError(
            f"Unsupported project fields: {', '.join(sorted(unknown_fields))}"
        )

    previous_repository_url = locked_project.repository_url

    for field, value in changes.items():
        setattr(locked_project, field, value)

    locked_project.full_clean()
    locked_project.save()

    if previous_repository_url != locked_project.repository_url:
        if not previous_repository_url:
            event = "linked"
        elif not locked_project.repository_url:
            event = "unlinked"
        else:
            event = "changed"
        if (
            locked_project.is_public
            and locked_project.status in (
                Project.Status.RECRUITING,
                Project.Status.IN_PROGRESS,
            )
        ):
            _schedule_repository_notifications(
                project=locked_project, actor=user, event=event
            )

    return locked_project


@transaction.atomic
def create_project_role(
    *,
    project,
    user,
    title,
    description="",
    positions=1,
    is_open=True,
):
    require_project_write_access(user)
    locked_project = Project.objects.select_for_update().get(
        pk=project.pk
    )

    require_project_owner(locked_project, user)

    if locked_project.status not in (
        Project.Status.DRAFT,
        Project.Status.RECRUITING,
    ):
        raise ValidationError(
            "Recruitment roles can only be created for draft or recruiting projects."
        )

    role = ProjectRole(
        project=locked_project,
        title=title,
        description=description,
        positions=positions,
        is_open=is_open,
    )

    role.full_clean()
    role.save()

    return role


@transaction.atomic
def update_project_role(
    *,
    role,
    user,
    title=None,
    description=None,
    positions=None,
    is_open=None,
):
    require_project_write_access(user)
    locked_project = Project.objects.select_for_update().get(
        pk=role.project_id
    )

    require_project_owner(locked_project, user)

    if locked_project.status not in (
        Project.Status.DRAFT,
        Project.Status.RECRUITING,
    ):
        raise ValidationError(
            "Recruitment roles cannot be edited at this project stage."
        )

    locked_role = ProjectRole.objects.select_for_update().get(
        pk=role.pk,
        project=locked_project,
    )

    if title is not None:
        locked_role.title = title

    if description is not None:
        locked_role.description = description

    if positions is not None:
        locked_role.positions = positions

    if is_open is not None:
        locked_role.is_open = is_open

    accepted_count = ProjectMembership.objects.filter(
        project=locked_project,
        project_role=locked_role,
        membership_role=ProjectMembership.MembershipRole.MEMBER,
    ).count()

    if locked_role.positions < accepted_count:
        raise ValidationError(
            "Positions cannot be fewer than the number of accepted members."
        )

    locked_role.full_clean()
    locked_role.save()

    return locked_role


@transaction.atomic
def publish_project(*, project, user):
    require_project_write_access(user)
    locked_project = Project.objects.select_for_update().get(
        pk=project.pk
    )

    require_project_owner(locked_project, user)

    if locked_project.status != Project.Status.DRAFT:
        raise ValidationError(
            "Only draft projects can be published."
        )

    if not locked_project.is_public:
        raise ValidationError(
            "Make the project public before publishing it."
        )

    if not locked_project.roles.filter(is_open=True).exists():
        raise ValidationError(
            "Add at least one open recruitment role before publishing."
        )

    locked_project.status = Project.Status.RECRUITING
    locked_project.full_clean()
    locked_project.save(update_fields=["status", "updated_at"])

    return locked_project


@transaction.atomic
def apply_to_project(*, project, applicant, role, message=""):
    require_project_write_access(applicant)
    require_authenticated_user(applicant)

    locked_project = Project.objects.select_for_update().get(
        pk=project.pk
    )

    if locked_project.owner_id == applicant.pk:
        raise ValidationError(
            "You cannot apply to your own project."
        )

    if (
        locked_project.status != Project.Status.RECRUITING
        or not locked_project.is_public
    ):
        raise ValidationError(
            "This project is not accepting applications."
        )

    locked_role = ProjectRole.objects.get(
        pk=role.pk,
        project=locked_project,
    )

    if not locked_role.is_open:
        raise ValidationError(
            "This recruitment role is closed."
        )

    if ProjectMembership.objects.filter(
        project=locked_project,
        user=applicant,
    ).exists():
        raise ValidationError(
            "You are already a member of this project."
        )

    if ProjectApplication.objects.filter(
        project=locked_project,
        applicant=applicant,
        status=ProjectApplication.Status.PENDING,
    ).exists():
        raise ValidationError(
            "You already have a pending application."
        )

    accepted_count = ProjectMembership.objects.filter(
        project=locked_project,
        project_role=locked_role,
        membership_role=ProjectMembership.MembershipRole.MEMBER,
    ).count()

    if accepted_count >= locked_role.positions:
        raise ValidationError(
            "All positions for this role are filled."
        )

    application = ProjectApplication(
        project=locked_project,
        applicant=applicant,
        role=locked_role,
        message=message,
        status=ProjectApplication.Status.PENDING,
    )

    application.full_clean()
    application.save()

    _schedule_application_notification(
        recipient=locked_project.owner,
        actor=applicant,
        notification_type=Notification.Type.PROJECT_APPLICATION,
        title="New project application",
        message=(
            f"{_display_name(applicant)} applied for "
            f"{locked_role.title} in {locked_project.title}."
        ),
        target_url=reverse("projects:applications", kwargs={"slug": locked_project.slug}),
        event_key=f"project-application:{application.pk}:submitted",
    )

    return application


@transaction.atomic
def accept_application(*, application, reviewer):
    require_project_write_access(reviewer)
    locked_project = Project.objects.select_for_update().get(
        pk=application.project_id
    )

    require_project_owner(locked_project, reviewer)

    locked_application = ProjectApplication.objects.select_for_update().get(
        pk=application.pk,
        project=locked_project,
    )

    if locked_project.status != Project.Status.RECRUITING:
        raise ValidationError(
            "Applications can only be accepted while recruiting."
        )

    if locked_application.status != ProjectApplication.Status.PENDING:
        raise ValidationError(
            "Only pending applications can be accepted."
        )

    role = ProjectRole.objects.select_for_update().get(
        pk=locked_application.role_id,
        project=locked_project,
    )

    if not role.is_open:
        raise ValidationError(
            "This recruitment role is closed."
        )

    if ProjectMembership.objects.filter(
        project=locked_project,
        user=locked_application.applicant,
    ).exists():
        raise ValidationError(
            "This developer is already a project member."
        )

    accepted_count = ProjectMembership.objects.filter(
        project=locked_project,
        project_role=role,
        membership_role=ProjectMembership.MembershipRole.MEMBER,
    ).count()

    if accepted_count >= role.positions:
        raise ValidationError(
            "This role has no available positions."
        )

    membership = ProjectMembership(
        project=locked_project,
        user=locked_application.applicant,
        membership_role=ProjectMembership.MembershipRole.MEMBER,
        project_role=role,
    )

    membership.full_clean()
    membership.save()

    locked_application.status = ProjectApplication.Status.ACCEPTED
    locked_application.reviewed_by = reviewer
    locked_application.reviewed_at = timezone.now()

    locked_application.full_clean()
    locked_application.save(
        update_fields=[
            "status",
            "reviewed_by",
            "reviewed_at",
            "updated_at",
        ]
    )

    # A developer may have older pending applications for
    # another role in the same project. Close those requests.
    ProjectApplication.objects.filter(
        project=locked_project,
        applicant=locked_application.applicant,
        status=ProjectApplication.Status.PENDING,
    ).exclude(
        pk=locked_application.pk
    ).update(
        status=ProjectApplication.Status.WITHDRAWN,
        updated_at=timezone.now(),
    )

    _schedule_application_notification(
        recipient=locked_application.applicant,
        actor=reviewer,
        notification_type=Notification.Type.APPLICATION_ACCEPTED,
        title="Project application accepted",
        message=f"Your application to {locked_project.title} was accepted.",
        target_url=reverse("projects:detail", kwargs={"slug": locked_project.slug}),
        event_key=f"project-application:{locked_application.pk}:accepted",
    )

    return membership


@transaction.atomic
def reject_application(*, application, reviewer):
    require_project_write_access(reviewer)
    locked_project = Project.objects.select_for_update().get(
        pk=application.project_id
    )

    require_project_owner(locked_project, reviewer)

    locked_application = ProjectApplication.objects.select_for_update().get(
        pk=application.pk,
        project=locked_project,
    )

    if locked_application.status != ProjectApplication.Status.PENDING:
        raise ValidationError(
            "Only pending applications can be rejected."
        )

    locked_application.status = ProjectApplication.Status.REJECTED
    locked_application.reviewed_by = reviewer
    locked_application.reviewed_at = timezone.now()

    locked_application.full_clean()
    locked_application.save(
        update_fields=[
            "status",
            "reviewed_by",
            "reviewed_at",
            "updated_at",
        ]
    )

    _schedule_application_notification(
        recipient=locked_application.applicant,
        actor=reviewer,
        notification_type=Notification.Type.APPLICATION_REJECTED,
        title="Project application declined",
        message=f"Your application to {locked_project.title} was declined.",
        target_url=reverse("projects:detail", kwargs={"slug": locked_project.slug}),
        event_key=f"project-application:{locked_application.pk}:rejected",
    )

    return locked_application


@transaction.atomic
def withdraw_application(*, application, applicant):
    require_project_write_access(applicant)
    require_authenticated_user(applicant)

    locked_project = Project.objects.select_for_update().get(
        pk=application.project_id
    )

    locked_application = ProjectApplication.objects.select_for_update().get(
        pk=application.pk,
        project=locked_project,
    )

    if locked_application.applicant_id != applicant.pk:
        raise PermissionDenied(
            "You cannot withdraw another developer's application."
        )

    if locked_application.status != ProjectApplication.Status.PENDING:
        raise ValidationError(
            "Only pending applications can be withdrawn."
        )

    locked_application.status = ProjectApplication.Status.WITHDRAWN
    locked_application.full_clean()
    locked_application.save(
        update_fields=["status", "updated_at"]
    )

    return locked_application


@transaction.atomic
def start_project(*, project, user):
    require_project_write_access(user)
    locked_project = Project.objects.select_for_update().get(
        pk=project.pk
    )

    require_project_owner(locked_project, user)

    if locked_project.status != Project.Status.RECRUITING:
        raise ValidationError(
            "Only recruiting projects can be started."
        )

    locked_project.status = Project.Status.IN_PROGRESS

    if not locked_project.started_at:
        locked_project.started_at = timezone.localdate()

    locked_project.full_clean()
    locked_project.save(
        update_fields=["status", "started_at", "updated_at"]
    )

    return locked_project


@transaction.atomic
def complete_project(*, project, user):
    require_project_write_access(user)
    locked_project = Project.objects.select_for_update().get(
        pk=project.pk
    )

    require_project_owner(locked_project, user)

    if locked_project.status != Project.Status.IN_PROGRESS:
        raise ValidationError(
            "Only in-progress projects can be completed."
        )

    locked_project.status = Project.Status.COMPLETED
    locked_project.completed_at = timezone.localdate()

    locked_project.full_clean()
    locked_project.save(
        update_fields=["status", "completed_at", "updated_at"]
    )

    return locked_project


@transaction.atomic
def cancel_project(*, project, user):
    require_project_write_access(user)
    locked_project = Project.objects.select_for_update().get(
        pk=project.pk
    )

    require_project_owner(locked_project, user)

    if locked_project.status in (
        Project.Status.COMPLETED,
        Project.Status.CANCELLED,
    ):
        raise ValidationError(
            "This project cannot be cancelled."
        )

    locked_project.status = Project.Status.CANCELLED
    locked_project.full_clean()
    locked_project.save(update_fields=["status", "updated_at"])

    return locked_project


def get_developer_projects(user):
    require_authenticated_user(user)

    projects = Project.objects.filter(
        Q(owner=user) | Q(memberships__user=user)
    ).distinct()

    return {
        "ongoing": projects.filter(
            status__in=[
                Project.Status.RECRUITING,
                Project.Status.IN_PROGRESS,
            ]
        ).order_by("-updated_at"),
        "completed": projects.filter(
            status=Project.Status.COMPLETED
        ).order_by("-completed_at"),
    }
