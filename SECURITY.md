# DeCode Security Policy

## Supported application versions

| Version | Status |
|---|---|
| v1.2.3 | Current stable production release |
| v1.2.2 and earlier | Superseded historical releases |

Security maintenance is focused on the current application
baseline. No separate long-term support policy is established.

## Authentication and account protection

- Email verification and account recovery.
- Dedicated tokens for newly issued verification links.
- Token expiration and account-specific validation.
- CSRF protection and resend request throttling.
- Generic verification resend responses.
- Existing account restrictions and authorization controls.

Verification and password-reset links are sensitive credentials.

## Authorization and privacy

- Server-side ownership and membership checks.
- Controlled access to private conversations and resources.
- Administrative moderation and account restrictions.
- Environment-based credential management.
- Restricted private storage access.

## Media security

Chat and Community use separate private media storage scopes.

Security controls include file validation, upload restrictions,
authorization, quotas, request budgets, lifecycle safeguards
and moderation controls.

Media validation does not guarantee malware-free files.
Users must observe unscanned-download warnings.

Existing centralized malware protection applies to its
supported upload workflows.

No malware scanner policy or configuration change is
introduced by this documentation revision.

## Known limitations

- Generic authentication responses do not completely eliminate
  timing-based account enumeration.
- IP-based throttling can be affected by proxy addressing
  and shared client IP addresses.
- Previously issued legacy verification tokens were subject
  to the documented v1.2.3 transition until original expiry.
- Malware detection cannot guarantee detection of every threat.
- Platform-dependent test exceptions are recorded in the
  applicable historical release evidence.
- Ambiguous storage objects require controlled reconciliation.
- Operational availability depends on external services.

## Reporting a vulnerability

Report security concerns privately to the authorized maintainer.

Use GitHub private vulnerability reporting if available.
Otherwise, use an approved private communication channel.

Do not publish:

- Credentials or authentication tokens.
- Private user information.
- Verification or password-reset URLs.
- Private storage URLs.
- Exploitable security details.

Do not perform intrusive testing against production accounts
or other users' information without explicit authorization.

## Report contents

Include the affected component, expected and observed
behavior, impact, prerequisites and privately shared
reproduction details.

## Disclosure

Allow the maintainer time to investigate and coordinate
remediation before public disclosure.

No fixed response-time guarantee is established.

## Related documentation

- [Current release](docs/releases/v1.2.3/README.md)
- [Workspace recovery policy](docs/security/DECODE_STORAGE_ORPHAN_RECOVERY_POLICY.md)
- [Media reconciliation](docs/operations/media-reservation-reconciliation.md)
- [Account erasure](docs/operations/account-erasure.md)
