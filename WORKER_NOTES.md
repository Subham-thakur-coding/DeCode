# DeCode - Background Processing and Maintenance

## Available management commands

The workspace maintenance commands include:

- process_storage_deletions
- reconcile_storage_upload_leases
- process_maintenance_batch

The existing newsletter outbox processing command is retained.

## Local verification

Run focused tests when changing worker behavior:

    .\.venv\Scripts\python.exe manage.py test workspace.tests.test_worker_management_commands

Run Django system checks:

    .\.venv\Scripts\python.exe manage.py check

## Maintenance workflow

A GitHub Actions maintenance workflow is defined at:

    .github/workflows/decode-maintenance.yml

The workflow is gated by the repository variable:

    DECODE_MAINTENANCE_ENABLED

The workflow must remain disabled for the initial public release
unless its production behavior, required credentials, billing,
concurrency, and operational safety have been separately verified.

A defined workflow does not mean scheduled processing is enabled.

## Storage deletion safety

Durable storage deletion processing is implemented through the
workspace maintenance services and commands.

Automatic physical cleanup of ambiguous orphan uploads is
not implemented.

The upload recovery system must not delete a physical object
unless its ownership and provenance are established by a
separately verified safety protocol.

Lease reconciliation does not itself remove physical files.

## Operational restrictions

Do not start background jobs from Django AppConfig.ready().

Do not run maintenance commands against production data
until their operational configuration is approved.

Do not assume that GitHub Actions or other scheduled
execution services are available at zero cost.

The production scheduler remains an operational dependency
requiring separate verification.
