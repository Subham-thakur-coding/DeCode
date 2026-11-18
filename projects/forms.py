
from django import forms

from .models import Project, ProjectRole


INPUT_CLASSES = (
    "w-full rounded-xl border border-white/10 "
    "bg-[#0B1425] px-4 py-3 text-sm text-white "
    "placeholder:text-slate-500 "
    "focus:border-cyan-400 focus:outline-none "
    "focus:ring-2 focus:ring-cyan-400/10"
)


class ProjectForm(forms.ModelForm):
    def clean_repository_url(self):
        from .github_validation import normalize_github_repository_url

        return normalize_github_repository_url(
            self.cleaned_data.get("repository_url")
        )
    class Meta:
        model = Project

        fields = [
            "title",
            "summary",
            "description",
            "goals",
            "repository_url",
            "demo_url",
            "is_public",
        ]

        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": INPUT_CLASSES,
                    "placeholder": "Project title",
                }
            ),
            "summary": forms.TextInput(
                attrs={
                    "class": INPUT_CLASSES,
                    "placeholder": "Describe your project briefly",
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "class": INPUT_CLASSES,
                    "rows": 7,
                    "placeholder": "Explain your project",
                }
            ),
            "goals": forms.Textarea(
                attrs={
                    "class": INPUT_CLASSES,
                    "rows": 4,
                    "placeholder": "What are you planning to achieve?",
                }
            ),
            "repository_url": forms.URLInput(
                attrs={
                    "class": INPUT_CLASSES,
                    "placeholder": "https://github.com/...",
                }
            ),
            "demo_url": forms.URLInput(
                attrs={
                    "class": INPUT_CLASSES,
                    "placeholder": "https://...",
                }
            ),
            "is_public": forms.CheckboxInput(
                attrs={
                    "class": (
                        "h-4 w-4 rounded border-white/20 "
                        "bg-[#0B1425] text-indigo-500"
                    ),
                }
            ),
        }


class ProjectRoleForm(forms.ModelForm):
    class Meta:
        model = ProjectRole

        fields = [
            "title",
            "description",
            "positions",
            "is_open",
        ]

        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": INPUT_CLASSES,
                    "placeholder": "e.g. Backend Developer",
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "class": INPUT_CLASSES,
                    "rows": 4,
                    "placeholder": "Responsibilities and expectations",
                }
            ),
            "positions": forms.NumberInput(
                attrs={
                    "class": INPUT_CLASSES,
                    "min": 1,
                    "max": 32767,
                }
            ),
            "is_open": forms.CheckboxInput(
                attrs={
                    "class": "h-4 w-4 rounded border-white/20",
                }
            ),
        }


class ProjectApplicationForm(forms.Form):
    message = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(
            attrs={
                "class": INPUT_CLASSES,
                "rows": 5,
                "placeholder": (
                    "Tell the project owner why you want to join"
                ),
            }
        ),
    )
