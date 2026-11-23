
<div align="center">

# DeCode

### Connect. Collaborate. Create.

**A developer community and collaboration platform by NetVibe.**

Discover developers. Build meaningful connections. Collaborate on projects. Showcase what you create.

[Explore DeCode](https://decode-1mqn.onrender.com) · [Report an Issue](https://github.com/Subham-thakur-coding/DeCode/issues)

</div>

---

## About DeCode

DeCode is a developer-focused platform designed to bring people, ideas, and projects together.

Whether you're exploring new technologies, looking for collaborators, building a team, or showcasing completed work, DeCode provides a connected workspace for your development journey.

Our goal is to make developer collaboration more accessible, organized, and meaningful.

## Features

### Developer Identity
- Developer registration and authentication
- Email verification and account recovery
- GitHub authentication
- Customizable developer profiles and avatars
- Developer discovery and networking

### Connections and Communication
- Send and manage developer connection requests
- Approval-based developer connections
- Private messaging between connected developers
- Group conversations with membership controls
- Real-time communication infrastructure

### Projects and Collaboration
- Create and publish development projects
- Describe project goals, roles, and required skills
- Discover collaboration opportunities
- Apply to join project teams
- Review and manage applications
- Manage project membership and lifecycle

### Developer Portfolio
- Showcase ongoing collaborations
- Highlight completed projects
- Display project participation on developer profiles
- Build a record of collaborative work

### Workspace and Resources
- Project collaboration workspaces
- Resource management
- Private file storage integration
- Controlled resource access and deletion workflows

### Trust and Safety
- Authentication and authorization controls
- Role-based access restrictions
- Platform moderation capabilities
- Account and content safety workflows
- Audit-oriented administrative operations

## Technology Stack

| Layer | Technology |
|---|---|
| Backend | Python, Django |
| Frontend | HTML, Tailwind CSS, JavaScript |
| Real-time communication | Django Channels, Daphne |
| Database | PostgreSQL |
| Cache and channel layer | Redis |
| Authentication | Django Allauth, GitHub OAuth |
| File storage | Appwrite |
| Email delivery | Brevo HTTPS transactional email |
| Application hosting | Render |
| Version control | Git, GitHub |

## Project Architecture

DeCode uses a modular Django architecture to separate responsibilities across its applications.

Core areas include authentication, developer profiles, connections, projects, communication, collaboration workspaces, moderation, and platform operations.

Production integrations are configured through environment variables rather than hardcoded credentials.

## Getting Started

### Prerequisites

- Python compatible with the project's pinned Django version
- PostgreSQL
- Redis
- Node.js and npm for frontend asset development
- Git

### 1. Clone the Repository

```bash
git clone https://github.com/Subham-thakur-coding/DeCode.git
cd DeCode
```

### 2. Create a Virtual Environment

On Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On Linux or macOS:

```bash
python -m venv .venv
source .venv/bin/activate
```

### 3. Install Python Dependencies

```bash
python -m pip install -r requirements.txt
```

### 4. Configure the Environment

Create a local `.env` file and configure the settings required by your development environment.

Depending on the features being used, configuration includes:

- Django application settings
- PostgreSQL database connection
- Redis connection
- GitHub OAuth credentials
- SMTP email settings
- Appwrite storage configuration

Never commit real credentials, private keys, or production connection strings.

Refer to the project's Django settings and deployment documentation for the exact required variable names.

### 5. Prepare the Database

After configuring the development database:

```bash
python manage.py migrate
```

### 6. Start the Development Server

```bash
python manage.py runserver
```

Open:

http://127.0.0.1:8000/

For real-time features, use the project's ASGI configuration and an appropriately configured Redis channel layer.

## Testing

Run Django's system checks:

```bash
python manage.py check
```

Check for missing migrations:

```bash
python manage.py makemigrations --check --dry-run
```

Run the automated test suite:

```bash
python manage.py test
```

The project includes automated coverage for authentication, collaboration, resource management, and other platform workflows.

## Security

DeCode is designed around controlled access to developer accounts, conversations, project teams, and collaboration resources.

Security considerations include:

- Server-side authentication and authorization
- Ownership and membership validation
- Restricted private resource access
- Secure environment-based configuration
- Moderation and administrative controls
- Storage lifecycle and cleanup safeguards

**Security reports:** Please avoid publicly disclosing credentials, private user information, or exploitable security details. Contact the repository maintainer through an appropriate private channel.

## Deployment

DeCode uses an ASGI application and can be deployed on a compatible Python hosting platform.

The repository includes a production build script:

```bash
bash build.sh
```

The ASGI application entry point is:

```text
config.asgi:application
```

Deployment requires correctly configured environment variables and external services.

Database migrations, administrative account provisioning, scheduled maintenance, and production verification should be handled through controlled operational procedures.

**Release status:** DeCode v1.0.0 is deployed. DeCode v1.0.1 is undergoing release preparation and has not yet been deployed.

See [CHANGELOG.md](CHANGELOG.md) and [version documentation](docs/releases/) for release history and motivations.

## Contributing

DeCode is currently maintained as a NetVibe project.

If you would like to suggest an improvement, report a bug, or discuss a feature, please use the repository's GitHub Issues section.

External code contributions should be coordinated with the maintainer before submitting substantial changes.

## License

Copyright © 2026 NetVibe.

DeCode is publicly viewable under an **all-rights-reserved** copyright policy. It is not open-source software.

See [LICENSE](LICENSE) for the applicable terms.

Public visibility of the source code does not automatically grant permission to reuse, redistribute, or modify it.

## Maintainer

**NetVibe**

GitHub: [Subham-thakur-coding](https://github.com/Subham-thakur-coding)

---

<div align="center">

**DeCode**

Connect. Collaborate. Create.

*Built by NetVibe.*

</div>
