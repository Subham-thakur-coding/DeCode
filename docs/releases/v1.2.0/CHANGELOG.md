# DeCode v1.2.0

Status: Release candidate. Not yet published.

## Chat

- Attachment support for direct and group conversations.
- Message actions, including reply, copy, edit and deletion.
- Updated chat interface and floating conversations.
- Media access controls and attachment lifecycle management.

## Community

- Photo posts and photo management.
- Comment interactions and likes.
- GIF comment integration through KLIPY.
- Updated Community interface and floating chat integration.

## Security and reliability

- Media validation and private storage architecture.
- Media quotas and request-budget enforcement.
- Durable upload reservations and recovery mechanisms.
- Concurrent upload and deletion safeguards.
- Bounded JSON processing and request hardening.
- Media evidence and account-erasure inspection improvements.
- Updated privacy and terms templates.
- Removal of the obsolete NetVibe Control SDK.

## Verified pre-release evidence

- PostgreSQL regression: 3313 of 3325 passed.
- Windows regression: 12 platform-dependent skips reported.
- Targeted Linux security QA: 16 of 16 passed.
- Exact original skipped-test reconciliation remains pending.
- Migration assertions: 48 of 48 passed.
- Windows/Linux snapshot consistency: 669 of 669 files.
- Existing scanner services remained active during Linux QA.

## Release conditions

Production storage, scanner, configuration, billing exposure,
credential review and deployment authorization must be verified.

No production deployment or GitHub release is authorized by
this document.
