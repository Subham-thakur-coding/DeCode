# DeCode v1.1.0

## Security and Malware Protection

- Centralized malware scanning for supported file uploads.
- Authenticated HTTPS communication with the remote scanner.
- Fail-closed upload protection when scanning is unavailable.
- Malware and suspicious content rejection.
- SHA-256 upload integrity verification.
- ClamAV signature freshness enforcement.
- Scanner timeout, concurrency and rate-limit protection.
- Automated malware incident reporting.
- Immediate and persistent security warnings.
- Superadmin incident review and audit logging.
- Human-controlled moderation decisions.

## Support Management

- Bug report management in the moderation dashboard.
- Contact request management.
- Status updates and private administrative notes.
- Search, filtering and status statistics.
- Authorized access to private bug screenshots.
- Administrative audit logging.

## Interface and Reliability

- Restored Kanban drag-and-drop functionality.
- Platform-wide Content Security Policy compatibility corrections.
- External JavaScript and CSS assets.
- Existing restrictive security policy preserved.

## Privacy and Terms

- Updated malware scanning disclosures.
- Updated security incident and upload policies.

## Verification

- Final regression: 2518 tests discovered.
- Passed: 2499.
- Environment-dependent skips: 19.
- Failures and errors: 0.
- Dedicated security regression: 306 passed.
- Support browser QA: 28 passed.
- Clean upload browser QA: 16 passed.
- Scanner outage browser QA: 6 passed.
- Final clean recovery QA: 6 passed.

Direct browser EICAR testing was prevented by endpoint
antivirus protection. Live scanner verification and
controlled application integration tests were used instead.

## Operational Requirements

The remote malware scanner must remain available for
new protected uploads. Scanner outages block affected
uploads without intentionally disabling unrelated features.

Existing stored files are not represented as having
undergone retroactive malware scanning.

Production verification is required before release sign-off.
