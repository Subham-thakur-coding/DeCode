# DeCode v1.0.1 ? Changelog

**Status:** Pending production release
**Compared with:** v1.0.0 and subsequent maintenance baseline

## Performance

- Optimized direct-conversation inbox database queries
  while preserving membership and connection permissions.

## Security

- Added login attempt throttling.
- Required POST confirmation for email verification.
- Strengthened avatar and support screenshot validation.
- Enforced Content Security Policy.
- Removed the obsolete NetVibe Control SDK requirement.

## GitHub integration

- Synchronized verified GitHub email status with the
  platform's account verification flag.
- Rejected automatic GitHub API redirects, including
  cross-host and HTTPS downgrade redirects.
- Preserved existing account-linking restrictions.

## Realtime and frontend reliability

- Migrated direct and group chat scripts to external assets
  compatible with the enforced Content Security Policy.
- Preserved message history, reconnection, and report actions.
- Corrected the newsletter status element used by
  submission feedback.

## Tests and verification

- 1,625 automated tests executed
- 1,616 passed
- 9 skipped
- 0 failures
- Django checks and migration consistency passed
- Local browser QA passed

## Motivation

Improve the safety and reliability of existing features
without expanding product scope.

## Deployment status

Not yet committed or deployed as v1.0.1.
