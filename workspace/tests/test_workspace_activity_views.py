
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from projects.models import Project, ProjectMembership
from workspace.models import ProjectActivity
from workspace.services import create_task, update_task_status
from workspace.models import ProjectTask


User = get_user_model()


class ActivityTimelineViewTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="timeline-owner@example.com",
            password="TestPassword123!",
        )

        cls.member = User.objects.create_user(
            email="timeline-member@example.com",
            password="TestPassword123!",
        )

        cls.outsider = User.objects.create_user(
            email="timeline-outsider@example.com",
            password="TestPassword123!",
        )

        cls.project = Project.objects.create(
            owner=cls.owner,
            title="Timeline Test Project",
            slug="timeline-test-project",
            summary="Testing timeline views.",
            description="Testing secure project activity pages.",
            status=Project.Status.IN_PROGRESS,
        )

        ProjectMembership.objects.create(
            project=cls.project,
            user=cls.member,
            membership_role=ProjectMembership.MembershipRole.MEMBER,
        )

        cls.url = reverse(
            "workspace:activity_timeline",
            kwargs={"slug": cls.project.slug},
        )

    def create_activity(self, title="Timeline Task"):
        return create_task(
            project=self.project,
            user=self.owner,
            title=title,
        )

    def test_owner_can_view_timeline(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "workspace/activity_timeline.html",
        )

    def test_member_can_view_timeline(self):
        self.client.force_login(self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

    def test_outsider_cannot_view_timeline(self):
        self.client.force_login(self.outsider)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_anonymous_user_redirected(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn("next=", response["Location"])

    def test_empty_timeline(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No activity yet")

    def test_created_task_appears(self):
        task = self.create_activity("Build Timeline API")

        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertContains(response, task.title)
        self.assertContains(response, "task created")

    def test_status_change_appears(self):
        task = self.create_activity()

        update_task_status(
            task=task,
            user=self.owner,
            status=ProjectTask.Status.IN_PROGRESS,
        )

        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertContains(response, "task status changed")
        self.assertContains(response, "IN_PROGRESS")

    def test_pagination_shows_twenty_per_page(self):
        for number in range(25):
            self.create_activity(f"Timeline Task {number}")

        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            len(response.context["activities"]),
            20,
        )
        self.assertTrue(
            response.context["page_obj"].has_next()
        )

    def test_second_page_contains_remaining_items(self):
        for number in range(25):
            self.create_activity(f"Timeline Task {number}")

        self.client.force_login(self.owner)

        response = self.client.get(
            self.url,
            {"page": 2},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            len(response.context["activities"]),
            5,
        )

    def test_invalid_page_is_handled(self):
        self.create_activity()

        self.client.force_login(self.owner)

        response = self.client.get(
            self.url,
            {"page": "invalid"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["page_obj"].number,
            1,
        )

    def test_completed_project_history_is_readable(self):
        self.create_activity()

        self.project.status = Project.Status.COMPLETED
        self.project.save(update_fields=["status"])

        self.client.force_login(self.member)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            len(response.context["activities"]),
            1,
        )

    def test_other_project_activity_is_not_displayed(self):
        other_project = Project.objects.create(
            owner=self.owner,
            title="Private Timeline Project",
            slug="private-timeline-project",
            summary="Separate project.",
            description="Testing activity isolation.",
            status=Project.Status.IN_PROGRESS,
        )

        create_task(
            project=other_project,
            user=self.owner,
            title="Private Project Task",
        )

        self.create_activity("Visible Project Task")

        self.client.force_login(self.member)

        response = self.client.get(self.url)

        self.assertContains(
            response,
            "Visible Project Task",
        )
        self.assertNotContains(
            response,
            "Private Project Task",
        )

    def test_activity_order_is_newest_first(self):
        first_task = self.create_activity("First Task")
        second_task = self.create_activity("Second Task")

        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        activities = list(response.context["activities"])

        self.assertEqual(
            activities[0].task_id_snapshot,
            second_task.pk,
        )
        self.assertEqual(
            activities[1].task_id_snapshot,
            first_task.pk,
        )

    def test_timeline_does_not_modify_activity(self):
        self.create_activity()

        before = ProjectActivity.objects.count()

        self.client.force_login(self.owner)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            ProjectActivity.objects.count(),
            before,
        )
