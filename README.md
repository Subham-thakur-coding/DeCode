# DeCode maintenance workflow configuration correction

This replaces ONLY `.github/workflows/decode-maintenance.yml`. The original scheduled workflow omitted `DJANGO_DEFAULT_FROM_EMAIL`, which is mandatory for DeCode SMTP mode.

Before activation, set GitHub Actions repository variable `DECODE_DEFAULT_FROM_EMAIL` to a verified sender, e.g. `DeCode <noreply@your-verified-domain.example>` (replace with your actual approved address). Keep `DECODE_MAINTENANCE_ENABLED` unset/false.

Important: This corrects the sender variable but does NOT establish production readiness. Verify hosted Postgres CA/hostname compatibility (`sslmode=verify-full`), Redis, Appwrite, SMTP egress, GitHub Actions free quota, cron reliability and production secrets before approval. Never put secrets in the YAML. The workflow is disabled unless `DECODE_MAINTENANCE_ENABLED=true`.

Installation: Extract to DeCode project root; review the file diff before any Git staging. Do not run production jobs locally.

Local checks: `python manage.py check`; YAML can also be inspected manually. No Git push/deploy is authorized.
