
from django import forms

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
