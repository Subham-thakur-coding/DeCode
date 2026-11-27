# DeCode v1.2.2

## Stability & Performance Update

Approval date: 27 November 2026

### Improvements

- Optimized accepted developer connection lookup.
- Reduced direct and group conversation authorization queries.
- Eliminated repeated attachment queries during WebSocket message refresh and synchronization.
- Consolidated media recovery inspection into a single aggregate query.
- Added permanent query-budget regression tests.
- Moved maintenance configuration validation before dependency installation.

### Measured database query improvements

| Operation | Before | After |
|---|---:|---:|
| WebSocket refresh/sync, 50 messages | 53 | 4 |
| WebSocket refresh/sync, 10 messages | 13 | 4 |
| Media recovery inspection | 6 | 1 |
| Direct chat authorization | 3 | 1 |
| Group chat authorization | 2 | 1 |
| Connected developer lookup | 2 | 1 |
| Direct chat page | 13 | 11 |
| Chat inbox | 9 | 8 |

These are isolated local database query measurements.
Production latency and memory improvements are not established.

### Quality assurance

- Automated tests discovered: 3381
- Automated tests passed: 3369
- Failures: 0
- Errors: 0
- Platform-dependent skipped tests: 12
- Python syntax checks: 562/562
- JavaScript syntax checks: 24/24
- Maintenance workflow checks: 58/58
- Authorization checks: 19/19
- Personal browser acceptance: Approved
- Final audited source fingerprints: Verified

### Accepted testing exception

Ten ClamAV Unix socket tests and two Workspace symbolic
link security tests were deferred because the Linux
environment was unavailable.

Their associated source code remains unchanged.
The skipped tests have not been reported as passed.
The release owner explicitly accepted this exception
on 27 November 2026.

### Preserved functionality and infrastructure

- Existing homepage, logo, tagline and visual identity.
- Existing Chat, Community and project functionality.
- Existing private media storage and authorization controls.
- Existing Ubuntu malware scanner source and configuration.
- Existing maintenance approval gates and batch limits.
- Existing database schema and application dependencies.
- Existing zero-additional-cost infrastructure.

### Release status

Stage 5: Officially approved.
Production deployment: Authorized.
Production verification: Pending.
GitHub release publication: Requires separate approval.
