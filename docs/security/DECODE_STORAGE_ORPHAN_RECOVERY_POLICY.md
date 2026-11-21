# DeCode — Private Workspace Upload Recovery Policy

**Status:** Production safety policy for Module 31.
**Scope:** Workspace file uploads stored locally or in private Appwrite Storage.
**Default:** Fail closed. **Automatic physical orphan deletion is disabled.**

## Security invariants

1. A storage filename, Appwrite deterministic file ID, storage destination fingerprint, or journal ownership token alone is **not proof of the current physical object's ownership**.
2. An `ACTIVE` upload owner must not be claimed for recovery. `UNKNOWN` legacy ownership must never authorize physical deletion.
3. A `RELEASED` owner may be atomically fenced when a recovery lease is granted. `FENCED` proves journal ownership transition, **not** physical object identity.
4. A `COMMITTED` upload or any file referenced by a live `WorkspaceResource` must not be deleted as an orphan.
5. Recovery journal transitions (`RECOVERING`, `RECOVERED`, `FAILED`) do not establish that a physical file was deleted. In particular, **do not invoke `complete_upload_recovery` to signify physical cleanup unless actual deletion has been independently verified**.
6. An ambiguous or interrupted upload must preserve the original error and leave cleanup to a controlled process. No path-only `storage.delete(name)` or ID-only `delete_file(file_id)` is allowed for orphan recovery.
7. Storage configuration identity must be checked before any investigation; a mismatch halts recovery.
8. File paths must pass `validate_workspace_storage_name` before inspection.
9. Every manual cleanup requires an audit trail and a separate verification that no committed or active resource references the object.

## Current implementation boundaries

- Upload registration, ownership release, fencing, recovery leases, and retry state are database-only controls.
- `AppwriteClient.upload_stream` does not automatically delete an ambiguous remote object after an upload failure.
- The existing resource-deletion worker serves *deliberately deleted, committed resources*; it is **not** an orphan-upload recovery worker and must not be reused for orphan cleanup.
- No safe atomic compare-and-delete mechanism has been demonstrated for local Windows paths, and no remote Appwrite object-generation conditional delete has been demonstrated.
- **Therefore no automated orphan physical deletion is authorized.**

## Manual investigation procedure (read-only first)

1. Record the journal intent UUID, project ID, expected storage backend and storage identity, canonical file name, timestamps, status, owner state, and any recovery lease. Do not expose Appwrite API keys.
2. Confirm the journal row is not `COMMITTED`, not `ACTIVE`, and is not linked to a resource. Treat `UNKNOWN` as ambiguous.
3. Confirm the configured storage destination still matches the recorded identity. Stop on mismatch.
4. Check for any live `WorkspaceResource` referencing the exact file name and storage destination. Stop if any exists.
5. Inspect the physical object *without modifying it*. Local: capture file metadata and any independently available evidence of origin. Appwrite: capture file metadata and any independently available evidence of object generation. A matching path, file ID, size, or timestamp alone is insufficient.
6. If provenance cannot be independently established, **leave the object untouched**. Record the unresolved case for later review. Never mark it physically deleted.
7. If an operator believes deletion is necessary, require a separate reviewed procedure that proves the current object's identity and prevents replacement between verification and deletion. Do not perform deletion using this policy alone.
8. Keep journal status and audit notes truthful. A database-only recovery completion is not evidence of storage deletion.

## Acceptance criteria for Module 31

- Targeted Appwrite ambiguous-cleanup regression passes.
- Upload ownership and recovery fencing regressions pass.
- Existing exact-upload and resource-deletion regressions pass (platform-specific skips documented).
- Django system check passes; migration check shows no unexpected changes.
- No new scheduled job or management command performs orphan physical deletion.
- Any remaining manual or unresolved orphan objects are documented as an operational limitation, not represented as automatically cleaned.

## Future enhancement (not a release blocker)

Implement per-upload object-generation provenance and an atomic, backend-supported conditional deletion mechanism, with adversarial replacement/race tests, before enabling automatic orphan cleanup. The design must be reviewed independently for local and Appwrite backends.
