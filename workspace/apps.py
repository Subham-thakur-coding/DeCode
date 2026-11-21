
from django.apps import AppConfig


class WorkspaceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "workspace"
    verbose_name = "DeCode Project Workspace"

    def ready(self):
        """
        Register standalone storage lifecycle models and
        workspace resource deletion signals.

        No upload or cleanup jobs are started here.
        No external storage requests are performed.
        """
        from . import storage_deletion_models  # noqa: F401
        from . import storage_upload_models  # noqa: F401
        from . import signals  # noqa: F401
