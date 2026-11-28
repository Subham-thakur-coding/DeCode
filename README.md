<div align="center">

# DeCode

### Connect. Collaborate. Create.

**A developer community and collaboration platform by NetVibe.**

Current stable application release: **v1.2.3**

[Explore DeCode](https://decode-1mqn.onrender.com)

</div>

---

## About DeCode

DeCode brings developers, ideas and projects together through
professional networking, communication and collaboration.

## Platform features

### Developer identity

- Email registration, verification and account recovery.
- GitHub authentication.
- Developer profiles, avatars, skills and portfolios.
- Developer discovery and connection requests.

### Communication

- Connection-based private messaging.
- Group conversations and membership controls.
- Real-time communication and floating Chat.
- Image and document attachments.
- Reply, copy, edit and delete-for-everyone actions.

### Community

- Community posts and photographs.
- Comments, likes and GIF interactions.
- Integrated developer communication.
- Community Guidelines and moderation controls.

### Projects and workspaces

- Project creation and discovery.
- Applications and team membership.
- Collaboration workspaces and task management.
- Private project resources.
- Completed project portfolios.

### Trust and safety

- Server-side authentication and authorization.
- Account restrictions and administrative moderation.
- Private storage and controlled media access.
- Upload validation, quotas and recovery safeguards.
- Centralized malware protection for supported uploads.
- Security incident reporting and audit controls.

Chat and Community media validation is not equivalent
to antivirus scanning. Users must observe download warnings.

## Technology stack

| Layer | Technology |
|---|---|
| Backend | Python, Django |
| Frontend | HTML, Tailwind CSS, JavaScript |
| Real-time | Django Channels, Daphne |
| Database | PostgreSQL |
| Cache and channel layer | Redis |
| Authentication | Django, Django Allauth, GitHub OAuth |
| Private application storage | Appwrite |
| Chat and Community media | Cloudflare R2 |
| Transactional email | Brevo HTTPS API |
| Application hosting | Render |
| Version control | Git, GitHub |

## Architecture

DeCode uses modular Django applications for accounts,
profiles, connections, projects, Chat, Community,
workspaces, moderation, notifications and platform operations.

Production credentials are managed through environment
configuration and must never be committed to Git.

## Local development

### Prerequisites

- Python compatible with requirements.txt.
- PostgreSQL and Redis for relevant integration testing.
- Node.js and npm for frontend asset development.
- Git and authorized repository access.

### Installation

Clone the private repository using authorized credentials:

    git clone https://github.com/Subham-thakur-coding/DeCode.git
    cd DeCode

Create a Windows virtual environment:

    python -m venv .venv
    .\.venv\Scripts\Activate.ps1

For Linux or macOS:

    python -m venv .venv
    source .venv/bin/activate

Install dependencies:

    python -m pip install -r requirements.txt

Configure a private local environment using the project's
settings and the integrations required for development.

Never use production credentials for routine local testing.

Prepare the intended development database:

    python manage.py migrate

Start development:

    python manage.py runserver

Real-time testing requires the appropriate ASGI and
channel-layer configuration.

## Verification

    python manage.py check
    python manage.py makemigrations --check --dry-run
    python manage.py test

Use isolated development or test databases.
Platform-dependent security tests require compatible environments.

## Production deployment

- Hosting: Render Free.
- Production branch: master.
- Latest stable application release: v1.2.3.
- Approved release commit:
  47c38139ff1aa567adc3fffb54923350b4cd8500

The production build installs dependencies, verifies security
configuration, collects static assets and applies migrations.

Superadmin provisioning is explicitly gated.

Deployment and maintenance operations require authorization.

See [Release notes](RELEASE_NOTES.md) and
[Worker notes](WORKER_NOTES.md).

## Documentation

- [Changelog](CHANGELOG.md)
- [Security policy](SECURITY.md)
- [Release notes](RELEASE_NOTES.md)
- [Maintenance operations](WORKER_NOTES.md)
- [Contribution guidelines](CONTRIBUTING.md)
- [Version documentation](docs/releases/)
- [Account erasure procedure](docs/operations/account-erasure.md)
- [Media reconciliation](docs/operations/media-reservation-reconciliation.md)

## Security reporting

Report vulnerabilities privately to the authorized maintainer.
Do not publish credentials, verification links, private data
or exploitable security details.

See [SECURITY.md](SECURITY.md).

## License

Copyright (c) 2026 NetVibe. All rights reserved.

DeCode is maintained in a private repository.
It is not open-source software.

Access does not grant permission to redistribute,
reuse or modify the software without authorization.

See [LICENSE](LICENSE).

---

**DeCode by NetVibe**

Connect. Collaborate. Create.
