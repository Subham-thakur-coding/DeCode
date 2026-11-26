# Changelog

## v1.2.0 - Release Candidate

- Added secure Chat media attachments and message actions.
- Added floating Chat and extended synchronization.
- Added Community photo posts, comment likes and GIF comments.
- Added separate private R2 media storage scopes.
- Added media quotas, request budgets and durable upload reservations.
- Added media recovery, cleanup and moderation evidence controls.
- Updated privacy and terms documentation.
- Removed obsolete NetVibe Control SDK files.
- Preserved existing centralized malware protection.

Release evidence and documented limitations:
`docs/releases/v1.2.0/ACCEPTANCE.md`.

All notable DeCode releases are documented here.

DeCode follows Semantic Versioning for published releases.
See the individual release documents for motivation, scope,
technical changes, and verification results.

## [Unreleased]

No changes documented yet.

## [1.0.1] - Pending release

**Theme:** Security, performance, and reliability.

### Why this release exists
Improve the safety, efficiency, and operational reliability
of the existing platform without introducing new product
features or redesigning the approved user interface.

### Improved
- Reduced unnecessary database queries in the messaging inbox.
- Improved GitHub account verification synchronization.
- Strengthened GitHub API redirect handling.
- Improved compatibility between chat pages and Content
  Security Policy enforcement.
- Improved newsletter submission feedback reliability.

### Security
- Added login attempt throttling.
- Changed email verification confirmation to POST.
- Strengthened avatar and screenshot upload validation.
- Added enforced Content Security Policy.
- Removed an obsolete NetVibe Control SDK dependency.

### Verification
- 1,625 automated tests executed.
- 1,616 passed; 9 skipped; 0 failures.
- Django system and migration checks passed.
- Local direct/group chat and CSP browser checks passed.

See [v1.0.1 documentation](docs/releases/v1.0.1/README.md).

## [1.0.0] - 2026-11-21

**Theme:** First production release.

### Added
- Developer registration, authentication, and profiles.
- Developer connections and discovery.
- Projects, applications, teams, and portfolios.
- Private messaging and group conversations.
- Collaboration workspaces and private resource storage.
- GitHub integration.
- Notifications, moderation, and support workflows.

### Release reference
Initial release commit: `cbd6e54`.

### Post-launch maintenance
Subsequent commits on November 21-23 addressed production
dependencies, migrations, transactional email, administration,
legal policies, health reporting, and removal of a temporary
NetVibe Control integration. These changes occurred after
the initial v1.0.0 release commit and are documented separately.

See [v1.0.0 documentation](docs/releases/v1.0.0/README.md).

[1.0.1]: docs/releases/v1.0.1/CHANGELOG.md
[1.0.0]: docs/releases/v1.0.0/CHANGELOG.md
