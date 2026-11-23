# DeCode v1.0.1

**Security, Performance & Reliability Release**
**Status:** Release candidate; not yet deployed

## Motivation

The first production release established the core DeCode
experience. Version 1.0.1 focuses on strengthening that
experience through measured performance improvements,
security hardening, and integration reliability.

## Goals

1. Preserve existing platform functionality and permissions.
2. Reduce unnecessary messaging database queries.
3. Strengthen authentication and email verification.
4. Improve GitHub integration safety and consistency.
5. Enforce browser security policies without breaking chat.
6. Improve reliability of existing newsletter feedback.
7. Validate changes through regression and browser testing.

## Compatibility

No intentional new features, UI redesign, or changes to
existing collaboration business rules.

## Verification

- Full Django suite: 1,625 tests, 9 skipped, 0 failures
- Django system check: passed
- Migration consistency: passed
- Git diff validation: passed
- Local chat and browser CSP QA: passed

Production deployment and final production QA remain pending.

## Detailed changes

See [v1.0.1 changelog](CHANGELOG.md).
