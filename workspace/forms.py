
from django import forms

from .file_validation import validate_workspace_file
from .models import WorkspaceResource
from projects.models import ProjectMembership

from .models import ProjectTask


class ProjectTaskForm(forms.ModelForm):
    class Meta:
        model = ProjectTask
        fields = [
            "title",
            "description",
            "priority",
            "assigned_to",
            "due_date",
        ]
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "placeholder": "Enter task title",
                    "maxlength": 200,
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "rows": 5,
                    "placeholder": "Describe the task...",
                }
            ),
            "due_date": forms.DateInput(
                attrs={"type": "date"},
                format="%Y-%m-%d",
            ),
        }

    def __init__(self, *args, project, **kwargs):
        super().__init__(*args, **kwargs)

        self.project = project

        member_ids = ProjectMembership.objects.filter(
            project=project,
            user__is_active=True,
        ).values_list("user_id", flat=True)

        self.fields["assigned_to"].queryset = (
            self.fields["assigned_to"]
            .queryset.filter(pk__in=member_ids)
            .order_by("email")
        )

        self.fields["assigned_to"].required = False
        self.fields["assigned_to"].empty_label = "Unassigned"

        self.fields["due_date"].required = False
        self.fields["due_date"].input_formats = ["%Y-%m-%d"]

    def clean_title(self):
        title = self.cleaned_data["title"].strip()

        if not title:
            raise forms.ValidationError(
                "Please enter a task title."
            )

        return title


class ProjectTaskStatusForm(forms.Form):
    status = forms.ChoiceField(
        choices=ProjectTask.Status.choices,
    )


# ==========================================================
# WORKSPACE FILE RESOURCE FORM
# ==========================================================


class WorkspaceFileResourceForm(forms.Form):
    title = forms.CharField(
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Enter resource title",
                "maxlength": 200,
            }
        ),
    )

    description = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 4,
                "placeholder": "Describe this resource...",
            }
        ),
    )

    uploaded_file = forms.FileField(
        required=True,
        widget=forms.ClearableFileInput(
            attrs={
                "accept": (
                    ".pdf,.txt,.md,.csv,.png,"
                    ".jpg,.jpeg,.webp,.zip"
                ),
            }
        ),
    )

    def clean_title(self):
        title = self.cleaned_data["title"].strip()

        if not title:
            raise forms.ValidationError(
                "Please enter a resource title."
            )

        return title

    def clean_uploaded_file(self):
        uploaded_file = self.cleaned_data["uploaded_file"]

        validate_workspace_file(uploaded_file)

        return uploaded_file


# ==========================================================
# WORKSPACE EXTERNAL LINK FORM
# ==========================================================


class WorkspaceLinkResourceForm(forms.Form):
    title = forms.CharField(
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Enter resource title",
                "maxlength": 200,
            }
        ),
    )

    description = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 4,
                "placeholder": "Describe this link...",
            }
        ),
    )

    external_url = forms.URLField(
        max_length=1000,
        widget=forms.URLInput(
            attrs={
                "placeholder": "https://example.com",
            }
        ),
    )

    def clean_title(self):
        title = self.cleaned_data["title"].strip()

        if not title:
            raise forms.ValidationError(
                "Please enter a resource title."
            )

        return title

    def clean_external_url(self):
        external_url = self.cleaned_data["external_url"].strip()

        if not external_url.startswith(("https://", "http://")):
            raise forms.ValidationError(
                "Please enter a valid HTTP or HTTPS URL."
            )

        return external_url
