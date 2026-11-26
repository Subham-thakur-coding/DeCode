# DeCode v1.2.0 Release Acceptance

Status: Release candidate preparation approved.
Production deployment: Not authorized.
GitHub release: Not authorized.

## Verified development evidence

- Consolidated PostgreSQL regression: 3313 passed,
  12 skipped, zero failures and zero errors.
- Targeted Linux security QA: 16 of 16 passed.
- Migration assertions: 48 of 48 passed.
- Windows/Linux QA snapshot integrity: 669 of 669 files.
- Django system check: passed.
- Migration consistency: passed.
- Credential review: 40 release-candidate findings
  classified as test-user fixture candidates and
  confirmed synthetic by the release owner.

## Approved evidence limitation

The original consolidated regression log containing
the exact identities of the 12 skipped tests was
not recovered.

The release owner explicitly accepted the separately
verified PostgreSQL and Linux test results.

The results must not be represented as a single
3325-of-3325 passing regression run.

## Production infrastructure verification

The release owner confirmed:

- Render deployment branch: master.
- All eight required R2 and KLIPY variables present.
- Separate private Chat and Community R2 buckets.
- Separately scoped R2 credentials.
- Current R2 usage within the free allowance.
- Existing production malware scanner connectivity.
- Temporary continuation of the existing laptop
  scanner dependency.

The laptop dependency remains a temporary exception,
not a permanent cloud-independent architecture.

## Malware signature reload evidence

On November 25, 2026, Freshclam downloaded and
validated official daily database version 28194.

Direct RELOAD notification was rejected because
the command is disabled.

Clamd SelfCheck detected the database modification
at 07:37:42 and successfully reloaded the database
at 07:37:55.

The automatic daemon reload took 13 seconds.
Subsequent database checks reported normal status.

No daemon restart was required.

## Database recovery

Neon production recovery availability was verified
through the Backup and Restore dashboard.

- Project: decode-production.
- Branch: production.
- Point-in-time recovery window: six hours.
- Actual restore operation: not performed.
- Existing snapshots: none.

Record the pre-migration recovery timestamp
immediately before deployment.

The migration
media_security.0004_conservative_legacy_reservations
uses a no-op reverse data migration handler.

Do not assume reversing the migration restores
the previous data state.

## Mandatory deployment controls

- Review production deployment security settings.
- Keep maintenance automation gates disabled
  until separately approved.
- Obtain explicit approval before pushing to master.
- Verify deployed commit and migration results.
- Complete production smoke tests promptly within
  the database recovery window.
- Obtain separate approval before GitHub release.
- Preserve existing malware protection and
  fail-closed behavior for protected upload routes.

## Cost

Additional cost incurred during release preparation:
zero.

Future provider usage and billing must continue
to be monitored.

## Non-debug deployment security verification

An isolated non-debug Django configuration check
was executed successfully through application
and Daphne initialization.

Verified security controls:

- DEBUG disabled.
- HTTPS redirection enabled.
- Secure session cookies enabled.
- Secure CSRF cookies enabled.
- Content-type protection enabled.
- X-Frame-Options DENY.
- Trusted HTTPS proxy header configured.
- HSTS duration: 31536000 seconds.
- Required security setting failures: zero.
- Blocked external Python socket attempts: zero.
- Internal loopback operations: two.

The deployment check reported two warnings:

- security.W005: HSTS includeSubDomains disabled.
- security.W021: HSTS preload disabled.

These warnings remain visible and are not silenced.

Recommendation: retain the existing host-level HSTS
policy until complete domain and subdomain HTTPS
coverage is verified.

The release owner explicitly approved retaining the
existing HSTS policy and accepting warnings W005
and W021 before local release commit preparation.

This verification used isolated local configuration,
not the actual Render runtime environment.

The actual production security configuration and
HTTP response behavior must be verified separately.

No application security settings were changed.

## Final local release authorization

The release owner explicitly authorized:

- Retaining the existing HSTS policy.
- Accepting security warnings W005 and W021.
- Final release candidate documentation.
- Local Git staging and release commit creation.

This authorization does not permit a Git push,
production deployment or GitHub release.

Actual Render runtime security verification
remains a production acceptance requirement.

The approved regression evidence limitation,
temporary scanner dependency and six-hour
database recovery window remain documented.

No actual database restore has been performed.
