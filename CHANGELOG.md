# DeCode Changelog

All notable application releases are documented here.

DeCode follows Semantic Versioning for published releases.

## Documentation maintenance

Documentation synchronization does not constitute a new
application release or change existing release tags.

## [1.2.3] - 2026-11-28

### Email Verification and Authentication Security Hotfix

- Fixed production email verification HTTP 403 errors.
- Corrected verification-page referrer policy.
- Added invalid and expired verification link recovery.
- Added secure verification email resend functionality.
- Introduced dedicated email verification tokens.
- Separated newly issued verification and password-reset tokens.
- Added resend throttling and generic responses.
- Preserved CSRF and existing account restrictions.

Verification: 384 successful automated test executions,
24 local browser checks and 10 production browser checks.

Repeated regression executions are included in these totals.

Production release commit: 47c3813.

See [v1.2.3 documentation](docs/releases/v1.2.3/README.md).

## [1.2.2] - 2026-11-27

### Stability and Performance Update

- Optimized Chat authorization and database queries.
- Improved WebSocket refresh and synchronization.
- Optimized media recovery inspection.
- Added permanent query-budget regression coverage.
- Improved maintenance configuration validation.

Verification: 3369 of 3381 automated tests passed.
Twelve Linux-dependent tests were explicitly deferred.
No failures or errors were reported.

Production browser acceptance: 10/10.

Performance measurements were obtained in local benchmarks,
not established as production latency improvements.

Production release commit: eee9287.

See [v1.2.2 changelog](docs/releases/v1.2.2/CHANGELOG.md).

## [1.2.1] - 2026-11-27

### Community Guidelines and Homepage Experience

- Redesigned the public homepage.
- Added twelve illustrative product demonstrations.
- Added animation controls and reduced-motion support.
- Improved responsive presentation.
- Updated Community Guidelines and media safety guidance.

No backend, database migration or dependency changes.

Production browser acceptance: 10/10.

Production release commit: 1fc46ca.

See [v1.2.1 documentation](docs/releases/v1.2.1/README.md).

## [1.2.0] - 2026-11-26

### Chat, Community and Secure Media

- Added Chat attachments and message actions.
- Added floating Chat and extended synchronization.
- Added Community photographs, likes and GIF comments.
- Introduced separate private Cloudflare R2 storage scopes.
- Added media quotas, request budgets and upload reservations.
- Added media recovery and moderation evidence controls.
- Updated privacy and terms documentation.
- Removed obsolete NetVibe Control SDK files.

Verification: 3313 of 3325 consolidated tests passed,
with twelve documented skips and separate targeted Linux QA.

Production browser acceptance: 10/10.

Production release commit: b57feb3.

See [v1.2.0 documentation](docs/releases/v1.2.0/README.md)
and [acceptance evidence](docs/releases/v1.2.0/ACCEPTANCE.md).

## [1.1.0]

### Centralized Malware Protection

- Introduced centralized malware protection for supported uploads.
- Added security incident reporting and administrative review.
- Improved support management and CSP compatibility.
- Updated privacy and upload safety disclosures.

Historical release verification: 2499 passed,
19 environment-dependent skips, zero failures or errors.

Production release commit: 3bbed04.

See [v1.1.0 changelog](docs/releases/v1.1.0/CHANGELOG.md).

## [1.0.1]

### Security, Performance and Reliability

- Optimized messaging inbox database queries.
- Improved GitHub verification synchronization.
- Strengthened GitHub redirect handling.
- Added login attempt throttling.
- Required POST confirmation for email verification.
- Strengthened avatar and screenshot validation.
- Enforced Content Security Policy.
- Removed obsolete NetVibe Control SDK dependency.

Historical verification: 1616 passed, 9 skipped,
zero failures across 1625 discovered tests.

Production release commit: 7747a50.

See [v1.0.1 documentation](docs/releases/v1.0.1/README.md).

## [1.0.0] - 2026-11-21

### First Public Production Release

- Developer registration, authentication and profiles.
- Developer connections and discovery.
- Projects, applications, teams and portfolios.
- Private messaging and group conversations.
- Collaboration workspaces and private resource storage.
- GitHub integration.
- Notifications, moderation and support workflows.

Initial release commit: cbd6e54.

Subsequent maintenance addressed dependencies, migrations,
transactional email, administration and legal policies.

See [v1.0.0 documentation](docs/releases/v1.0.0/README.md).
