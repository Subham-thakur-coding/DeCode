
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils.text import slugify
from .github_validation import normalize_github_repository_url

class Project(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        RECRUITING = "RECRUITING", "Recruiting"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_projects",
    )

    title = models.CharField(max_length=180)
    slug = models.SlugField(max_length=220, unique=True)

    summary = models.CharField(max_length=300)
    description = models.TextField()
    goals = models.TextField(blank=True)

    required_skills = models.ManyToManyField(
        "profiles.Skill",
        blank=True,
        related_name="projects_requiring_skill",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )

    is_public = models.BooleanField(default=True)

    repository_url = models.URLField(blank=True)
    demo_url = models.URLField(blank=True)

    started_at = models.DateField(null=True, blank=True)
    completed_at = models.DateField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "-created_at"]),
        ]

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        self.repository_url = normalize_github_repository_url(
            self.repository_url
        )
        if self.completed_at and self.status != self.Status.COMPLETED:
            raise ValidationError({
                "completed_at": "Only completed projects may have a completion date."
            })

        if (
            self.started_at
            and self.completed_at
            and self.completed_at < self.started_at
        ):
            raise ValidationError({
                "completed_at": "Completion date cannot precede start date."
            })

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.title)[:180] or "project"
            candidate = base_slug
            counter = 2

            while Project.objects.filter(slug=candidate).exclude(
                pk=self.pk
            ).exists():
                suffix = f"-{counter}"
                candidate = f"{base_slug[:220 - len(suffix)]}{suffix}"
                counter += 1

            self.slug = candidate

        super().save(*args, **kwargs)


class ProjectRole(models.Model):
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="roles",
    )

    title = models.CharField(max_length=100)
    description = models.TextField(blank=True)

    required_skills = models.ManyToManyField(
        "profiles.Skill",
        blank=True,
        related_name="project_roles",
    )

    positions = models.PositiveSmallIntegerField(default=1)
    is_open = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.project.title} - {self.title}"

    def clean(self):
        super().clean()

        if self.positions < 1:
            raise ValidationError({
                "positions": "At least one position is required."
            })


class ProjectApplication(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ACCEPTED = "ACCEPTED", "Accepted"
        REJECTED = "REJECTED", "Rejected"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="applications",
    )

    applicant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="project_applications",
    )

    role = models.ForeignKey(
        ProjectRole,
        on_delete=models.PROTECT,
        related_name="applications",
    )

    message = models.TextField(max_length=2000, blank=True)

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_project_applications",
    )

    reviewed_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "applicant"],
                condition=Q(status="PENDING"),
                name="unique_pending_project_application",
            ),
        ]

    def __str__(self):
        return f"{self.applicant} - {self.project.title} ({self.status})"

    def clean(self):
        super().clean()

        if self.project_id and self.applicant_id:
            if self.project.owner_id == self.applicant_id:
                raise ValidationError(
                    "Project owners cannot apply to their own projects."
                )

        if self.role_id and self.project_id:
            if self.role.project_id != self.project_id:
                raise ValidationError({
                    "role": "The selected role belongs to another project."
                })


class ProjectMembership(models.Model):
    class MembershipRole(models.TextChoices):
        OWNER = "OWNER", "Owner"
        MEMBER = "MEMBER", "Member"

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="memberships",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="project_memberships",
    )

    membership_role = models.CharField(
        max_length=10,
        choices=MembershipRole.choices,
        default=MembershipRole.MEMBER,
    )

    project_role = models.ForeignKey(
        ProjectRole,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="memberships",
    )

    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["joined_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "user"],
                name="unique_project_membership",
            ),
            models.UniqueConstraint(
                fields=["project"],
                condition=Q(membership_role="OWNER"),
                name="unique_project_owner_membership",
            ),
        ]

    def __str__(self):
        return f"{self.user} - {self.project.title}"

    def clean(self):
        super().clean()

        if self.project_id and self.user_id:
            if self.membership_role == self.MembershipRole.OWNER:
                if self.project.owner_id != self.user_id:
                    raise ValidationError(
                        "Only the project creator can have owner membership."
                    )
            elif self.project.owner_id == self.user_id:
                raise ValidationError(
                    "The project creator must have owner membership."
                )

        if self.project_role_id and self.project_id:
            if self.project_role.project_id != self.project_id:
                raise ValidationError({
                    "project_role": "This role belongs to another project."
                })
