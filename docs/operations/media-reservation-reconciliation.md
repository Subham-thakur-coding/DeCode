# DeCode v1.2.0
## Interrupted Media Upload Reconciliation

### Purpose

Protect storage accounting when an upload is interrupted
before its final database state can be confirmed.

This procedure applies to the private Chat and Community
Cloudflare R2 media buckets.

It does not replace the centralized malware protection
used by existing protected application modules.

### Safety rules

- RESERVED, STORED and CLEANUP reservations retain quota.
- RELEASED reservations do not retain active storage quota.
- An uncertain remote upload must not be assumed absent.
- A missing remote object alone does not prove that an
  earlier in-flight upload cannot still complete.
- Never manually change a reservation to RELEASED.
- Never delete reservation rows to bypass quota controls.
- Never delete an object referenced by active media.
- Never publish private object keys or signed URLs.
- Never transfer private files to an external scanner
  without authorization.

### Legacy migration

Migration 0004 conservatively marks existing RESERVED
reservations without an upload-attempt timestamp.

The original creation timestamp is used as a conservative
marker, not as proof that an upload actually occurred.

The migration does not delete objects, release quota,
change ownership or make remote storage requests.

Apply the migration before enabling the new upload
workflows. Do not rerun its data operation against an
actively uploading production application.

### Read-only inspection

From an authorized environment configured for the
intended database, run:

    python manage.py inspect_interrupted_media --limit 25

This identifies stale RESERVED reservations older than
the inspection threshold.

Review the reported reservation identifiers, scope,
age and retained bytes.

The command does not release quota or delete objects.

### Administrator investigation

1. Verify the intended environment and database.
2. Record the reservation identifier and current state.
3. Determine whether the reservation has an active
   Chat attachment or Community photograph reference.
4. Confirm whether any upload operation could still
   be running or complete later.
5. Inspect the correct private R2 bucket using authorized
   administrative access.
6. Record the observed remote object status.
7. Preserve quota whenever the outcome is uncertain.

Do not copy credentials, signed URLs, private filenames
or object keys into public support conversations.

### Existing cleanup workflow

Inspect eligible cleanup records:

    python manage.py recover_media_cleanup --limit 25

Inspect stale unbound stored objects:

    python manage.py recover_chat_orphans --limit 25
    python manage.py recover_community_orphans --limit 25

These commands default to inspection mode.

After explicit authorization, existing recovery commands
may schedule eligible STORED objects for cleanup and
process eligible CLEANUP reservations.

They must retain existing reference checks, age checks,
request budgets and remote deletion confirmation.

### Uncertain RESERVED reservations

No general automatic release mechanism is authorized
for reservations with a recorded upload attempt.

A reservation must remain protected until a separately
reviewed reconciliation operation can establish a safe
outcome, including the absence of in-flight uploads.

This document does not authorize direct database updates
or manual remote deletion as a substitute for that
operation.

### Operational escalation

If retained reservations accumulate:

- Record the number of stale reservations.
- Record the total retained storage quota.
- Investigate provider connectivity and application errors.
- Review whether additional uploads should be paused.
- Escalate unresolved cases to the platform administrator.

Do not increase storage limits or activate paid services
without authorization.

### Completion criteria

A reconciliation incident is complete only after its
outcome is verified, storage accounting is consistent,
active references are protected and the administrative
decision is recorded.

If any of these conditions cannot be established, the
incident remains open and the reservation remains retained.
