# DeCode v1.2.3 Changelog

## Fixed

- Resolved production email verification HTTP 403 errors.
- Corrected verification-page referrer policy.
- Added invalid and expired verification link recovery.
- Added secure verification email resend.
- Added verification recovery access from login.

## Security improvements

- Dedicated email verification token generator.
- Separation of newly issued verification and reset tokens.
- Prevention of cross-purpose token acceptance for new tokens.
- Verification token invalidation after successful verification.
- Preserved expiration and account-specific validation.
- Resend request throttling.
- Generic resend responses.
- Preserved CSRF, account restrictions and authorization.
- Preserved existing password-reset functionality.

## Verification

384 successful automated test executions.
24 local personal browser acceptance checks.
10 production browser acceptance checks.

Total recorded successful executions: 418.

Repeated automated regression runs are included.

## Compatibility

No new dependencies or migrations.
No database reset or secret-key rotation.
No workflow, malware system or R2 configuration changes.
No additional infrastructure cost.

## Release status

Stable production release published on 28 November 2026.

Release commit: 47c3813.

See README.md for accepted security limitations.
