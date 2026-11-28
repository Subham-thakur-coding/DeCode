# DeCode v1.2.3

## Email Verification and Authentication Security Hotfix

- Release date: 28 November 2026.
- Classification: Stable production patch release.
- Production branch: master.
- Release commit:
  47c38139ff1aa567adc3fffb54923350b4cd8500

## Purpose

Resolve production email verification failures and improve
authentication token isolation and verification recovery.

## Quality assurance

- Successful automated test executions: 384/384.
- Final SQLite account regression: 79/79.
- Final PostgreSQL account regression: 79/79.
- Dedicated token security tests: 12/12.
- Local personal browser acceptance: 24/24.
- Production browser acceptance: 10/10.
- Total recorded successful executions: 418/418.
- Approved release files verified: 10/10.

Automated totals include repeated regression executions.
No automated failures or errors were reported.

## Production acceptance

- Hosting: Render Free.
- Recorded deployment duration: 1 minute 17 seconds.
- Production acceptance: Approved.
- GitHub annotated tag and stable release: Published.
- Additional infrastructure cost: INR 0.

## Compatibility

No new dependencies, migrations, database reset,
secret-key rotation, workflow changes, R2 storage changes
or centralized malware protection changes.

## Accepted security limitations

Legacy verification tokens were subject to the original
expiration transition. The recorded token lifetime was
3600 seconds.

Generic resend responses do not completely eliminate
timing-based enumeration.

IP-based throttling may be affected by shared IP addresses
and reverse-proxy configuration.

Verification links must be treated as sensitive credentials.

## Release closure

The release owner approved production acceptance and
GitHub publication.

This retrospective documentation does not reopen the
completed release or authorize further deployment.

See [CHANGELOG.md](CHANGELOG.md).
