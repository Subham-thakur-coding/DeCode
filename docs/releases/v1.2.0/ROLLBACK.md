# DeCode v1.2.0 Rollback Plan

## Known previous release

Version: v1.1.0
Local baseline commit: 3bbed04

Verify the actual production commit and rollback availability
before deploying v1.2.0.

## Rollback triggers

- Authentication or authorization regression.
- Private media exposure.
- Malware protection regression.
- Failed migrations or application startup.
- Critical Chat or Community failure.
- Uncontrolled storage or request costs.
- Data integrity or recovery failure.

## Immediate response

1. Stop further release actions.
2. Keep maintenance workflows disabled.
3. Preserve logs and database evidence.
4. Prevent unsafe upload activity where necessary.
5. Notify the release owner.

## Application rollback

Verify the previous production deployment is available.
Restore the approved previous application version only after
checking database schema compatibility.

Do not automatically reverse migrations, delete media objects,
remove reservations or reset the database.

## Database safety

Confirm a recoverable backup before deployment.
Assess migration reversibility and data written by v1.2.0.
If compatibility is uncertain, stop and prepare a reviewed
recovery procedure before changing the production database.

## Verification after recovery

- Authentication and existing platform workflows.
- Malware scanner connectivity and fail-closed behavior.
- Database integrity.
- Private media access.
- Application health and error logs.

This is a proposed rollback procedure. Actual provider rollback
availability and backup recovery remain mandatory checks.
