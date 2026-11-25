"""Security-enforced Django administration forms."""

from .forms import DeveloperProfileForm


class DeveloperProfileAdminForm(DeveloperProfileForm):
    """Apply centralized avatar security to administrative uploads.

    Retain all editable model fields for authorized administrators.
    Allow Django admin to configure the skills field and its widget.
    """

    skills = None

    class Meta(DeveloperProfileForm.Meta):
        fields = "__all__"
