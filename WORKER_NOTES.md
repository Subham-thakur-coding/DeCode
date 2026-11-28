# DeCode Background Processing and Maintenance

## Available management commands

Workspace and newsletter operations:

- process_storage_deletions
- reconcile_storage_upload_leases
- process_newsletter_outbox
- process_maintenance_batch

Media inspection and recovery:

- inspect_interrupted_media
- recover_media_cleanup
- recover_chat_orphans
- recover_community_orphans

Account erasure inspection:

- inspect_account_erasure

Inspection commands must not be interpreted as proof of
completed deletion or reconciliation.

## GitHub Actions maintenance

Workflow:

    .github/workflows/decode-maintenance.yml

The workflow supports scheduled and manual execution.

Configured schedule:

    17 */6 * * *

Scheduled execution is subject to GitHub availability.

## Approval variables

| Main gate | Media gate | Behavior |
|---|---|---|
| false | false | Maintenance job skipped |
| false | true | Maintenance job skipped |
| true | false | Existing maintenance without media |
| true | true | Combined maintenance including media |

Main gate:

    DECODE_MAINTENANCE_ENABLED

Media gate:

    DECODE_MEDIA_MAINTENANCE_ENABLED

Both variables must be explicitly approved before enabling
combined maintenance.

Actual variable values are operational configuration,
not permanent release documentation.

## Batch limits

- Workspace deletion limit: 25.
- Newsletter processing limit: 20.
- Combined media processing limit: 5.
- Workflow timeout: 8 minutes.
- Concurrent workflow cancellation: disabled.

Required configuration is validated before dependency
installation. Combined media maintenance also validates
its required R2 configuration before execution.

## Operational safety

- Verify the intended production environment.
- Preserve storage ownership and reference checks.
- Do not bypass quota or reservation safeguards.
- Do not manually release uncertain reservations.
- Do not automatically delete ambiguous workspace objects.
- Do not start background jobs from AppConfig.ready().
- Do not expose credentials or private object identifiers.
- Review execution results and billing exposure.

Disabling an approval variable is not a guaranteed
cancellation mechanism for an already-running job.

## Verification

Run relevant isolated regression tests when worker code changes.

    python manage.py check

See the existing workspace and media security test suites.

## Related procedures

- [Workspace orphan recovery](docs/security/DECODE_STORAGE_ORPHAN_RECOVERY_POLICY.md)
- [Media reconciliation](docs/operations/media-reservation-reconciliation.md)
- [Account erasure](docs/operations/account-erasure.md)

This document does not authorize maintenance execution,
variable changes, destructive cleanup or paid services.
