
from django import forms

from moderation.models import ModerationReport


class ModerationReportForm(forms.Form):
    """
    Collects the report reason and optional explanation.

    The target type, target ID, and reporter are supplied
    by the server-side view, not editable form fields.

    Target authorization is performed by the
    moderation.services.submit_report() service.
    """

    reason = forms.ChoiceField(
        label="Reason for reporting",
        choices=[
            ("", "Select a reason"),
            *[
                (value, label)
                for value, label
                in ModerationReport.Reason.choices
                if value != ModerationReport.Reason.MALWARE
            ],
        ],
        required=True,
        widget=forms.Select(
            attrs={
                "class": (
                    "w-full rounded-xl border border-white/10 "
                    "bg-[#101827] px-4 py-3 text-sm "
                    "text-slate-100 outline-none "
                    "focus:border-indigo-400 "
                    "focus:ring-2 focus:ring-indigo-500/20 decode-report-select"
                ),
            }
        ),
    )

    description = forms.CharField(
        label="Additional details",
        required=False,
        max_length=2000,
        widget=forms.Textarea(
            attrs={
                "rows": 5,
                "placeholder": (
                    "Explain what happened and why "
                    "you are reporting this content."
                ),
                "class": (
                    "w-full resize-y rounded-xl "
                    "border border-white/10 "
                    "bg-[#101827] px-4 py-3 "
                    "text-sm text-white "
                    "placeholder:text-slate-500 "
                    "outline-none "
                    "focus:border-indigo-400 "
                    "focus:ring-2 focus:ring-indigo-500/20"
                ),
            }
        ),
    )

    def clean_description(self):
        return (
            self.cleaned_data.get("description") or ""
        ).strip()
