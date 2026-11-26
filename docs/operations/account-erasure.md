# DeCode administrator-led account erasure procedure

## Scope

This procedure covers account erasure review, including
DeCode v1.2.0 Chat and Community media.

It is not an automatic account deletion mechanism.
Inspection does not constitute completed erasure.

## Authorization

Only the authorized platform administrator may coordinate
an account erasure request.

Verify account ownership and the requester's identity.
Record the request and any applicable retention obligations.
Never use this procedure to remove the dedicated Superadmin.

## Initial containment

Deactivate the verified account through the authorized
administrative interface.

Review existing sessions, authentication credentials,
WebSocket connections and in-flight requests.

Deactivation alone does not prove that every existing
request or signed media URL has expired.

Establish operational quiescence before destructive work.

## Read-only inspection

From an authorized environment connected to the intended
database, run:

    python manage.py inspect_account_erasure --user-id ACCOUNT_ID

Replace ACCOUNT_ID with the verified numeric identifier.

The command reports media reservation counts, retained
bytes, uncertain uploads and GIF counter presence.

It does not delete or modify any data.

## Protected dependencies

Review all relationships before authorizing deletion:

- Owned projects and project memberships.
- Created direct and group conversations.
- Messages, attachments and conversation memberships.
- Community posts, photographs, comments and likes.
- Created workspace tasks and uploaded resources.
- Developer profile, avatar and authentication records.
- Notifications, support requests and bug reports.
- Moderation reports, restrictions, actions and audit logs.
- Media reservations and their protected references.

Do not bypass PROTECT relationships.

Deleting a direct conversation may affect another user's
messages and attachments. Review third-party interests.

## Media handling

Use separately authorized, reviewed media-removal
operations that preserve existing lifecycle protections.

For STORED media, resolve active references before
scheduling ordinary cleanup.

CLEANUP reservations remain counted until the managed
cleanup service confirms remote deletion.

Never manually set a reservation to RELEASED.

RESERVED reservations with an upload-attempt marker
must follow the media reservation reconciliation procedure.

A missing remote object is not sufficient proof that
an interrupted upload cannot complete later.

Do not delete reservation records to bypass storage quotas.

Existing Appwrite files, avatars, workspace resources
and support screenshots require their own storage-aware
review. Do not apply R2 cleanup logic to those files.

## GIF rate-limit records

The account-specific counter uses the key:

    klipy:user:ACCOUNT_ID

Review its removal during the final authorized erasure
operation after establishing that no request can recreate it.

Do not remove the global KLIPY counter or shared
monthly media request budgets.

## Moderation and retention

Review whether moderation evidence, audit records,
backups or other records must be retained.

Document the basis, scope and applicable retention period.

Do not destroy evidence or claim full erasure while
identifiable retained records remain unresolved.

## Final execution gate

A separate reviewed execution plan is required before
deleting or anonymizing account records.

This plan must cover all protected dependencies,
third-party content, remote storage, sessions, provider
records and applicable retention obligations.

No direct SQL deletion, forced cascade, bulk admin
deletion or manual quota release is authorized by
this document.

## Completion

Record the verified outcome and any outstanding
retention or reconciliation obligations.

Do not mark an account fully erased solely because it
has been deactivated or its media has been hidden.

This procedure introduces no additional paid service
and does not modify centralized malware protection.
