# DeCode - Production Release Preparation

## Runtime

Python version: 3.14.5

The production build uses Python dependencies from requirements.txt.

The compiled Tailwind CSS file is included in the Git repository.
Node.js and npm are not required by the current Render build script.

## Render build command

bash build.sh

## Render start command

daphne -b 0.0.0.0 -p "${PORT:-10000}" config.asgi:application

## Build behavior

The build script:

1. Installs Python dependencies.
2. Collects static files using Django.
3. Produces the production static-file manifest.

Database migrations are not executed by build.sh.

## Production requirements

Before the first public release, verify:

- Render runtime compatibility with Python 3.14.5.
- Required production environment variables.
- PostgreSQL TLS connectivity to Neon.
- Redis TLS connectivity.
- Appwrite storage configuration and credentials.
- Django static-file manifest and asset delivery.
- Daphne HTTP and WebSocket connectivity.
- Production database migrations.
- Dedicated production Superadmin account.
- Authentication, email verification, and GitHub integration.
- GitHub Actions billing and scheduler safeguards.

## Release controls

Production migrations must be performed through a controlled procedure.

The maintenance workflow is defined but remains disabled until
explicitly enabled and operationally verified.

Automatic physical orphan-upload cleanup is not implemented.

This document does not establish deployment success, hosting
availability, or zero-cost eligibility.
