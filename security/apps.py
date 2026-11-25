from django.apps import AppConfig


class SecurityConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "security"
    verbose_name = "Upload Security"

    def ready(self):
        from security.model_guards import register_model_guards
        register_model_guards()
