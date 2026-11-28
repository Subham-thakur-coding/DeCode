# DeCode Production Release and Deployment Notes

## Current stable application release

- Version: v1.2.3.
- Release date: 28 November 2026.
- Production branch: master.
- Approved release commit:
  47c38139ff1aa567adc3fffb54923350b4cd8500
- Hosting: Render Free.
- Production website: https://decode-1mqn.onrender.com
- Production acceptance: 10/10 operator-confirmed.
- Additional infrastructure cost at release: INR 0.

The application release was approved and published.
Documentation-only maintenance does not create a new version.

## Runtime

Python dependencies are installed from requirements.txt.

Compiled frontend assets are included in the repository.
The current production build does not install Node.js packages.

## Build command

    bash build.sh

## Start command

    daphne -b 0.0.0.0 -p "${PORT:-10000}" config.asgi:application

## Production build sequence

1. Install pinned Python dependencies.
2. Verify production security configuration.
3. Collect production static files.
4. Apply database migrations.
5. Run Superadmin provisioning only when explicitly enabled.

Production migrations are part of the existing build process.

The provisioning gate must not be enabled for routine builds.

## Production integrations

- PostgreSQL.
- Redis.
- Appwrite private storage.
- Separate Cloudflare R2 Chat and Community storage.
- Brevo transactional email.
- GitHub OAuth.
- Existing centralized malware protection.

## Release controls

Before an authorized deployment, verify:

- Approved source commit and release scope.
- Required production configuration.
- Security gate and dependency compatibility.
- Database and storage connectivity.
- Static assets and ASGI functionality.
- Authentication and authorization.
- Maintenance configuration and billing exposure.
- Production acceptance and rollback readiness.

Do not assume that a documentation-only push cannot trigger
Render automatic deployment.

Check deployment settings before synchronizing documentation
with the production branch.

## Maintenance

Maintenance automation is separately approval-gated.

See [WORKER_NOTES.md](WORKER_NOTES.md).

## Historical evidence

Existing version tags and release acceptance records must
remain unchanged.

See [CHANGELOG.md](CHANGELOG.md) and [release documentation](docs/releases/).

Hosting availability and continued free-tier eligibility
are not guaranteed by historical release acceptance.
