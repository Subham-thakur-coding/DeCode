# DeCode v1.2.0 Release Candidate

## Release purpose

Expand Chat and Community functionality while preserving
existing DeCode security and moderation requirements.

## Storage and media security

- Separate private storage for Chat and Community media.
- Server-side file validation and access authorization.
- Upload reservations, quota controls and recovery mechanisms.
- Preserve existing scan-required upload protections.
- Never describe unscanned media as malware-free.

## Pre-deployment checklist

- Confirm the intended release file inventory.
- Resolve all credential review findings.
- Confirm private R2 configuration and scoped credentials.
- Confirm current provider usage and billing exposure.
- Confirm production malware scanner health and fail-closed behavior.
- Verify automatic signature reload evidence.
- Resolve or explicitly approve existing local scanner dependency.
- Verify production configuration and deployment checks.
- Confirm database backup and migration recovery feasibility.
- Keep maintenance workflows disabled until separately authorized.
- Obtain explicit production deployment approval.

## Post-deployment checklist

- Verify the deployed commit.
- Verify migrations and static assets.
- Verify authentication, Chat and Community functionality.
- Verify authorized and unauthorized media access.
- Verify existing malware-protected upload paths.
- Verify production logs and error handling.
- Obtain separate GitHub release approval.

## Release status

Not published. Final production approval remains pending.
