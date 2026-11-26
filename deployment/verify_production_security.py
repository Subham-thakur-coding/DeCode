import os
import sys
from pathlib import Path


ACCEPTED_WARNINGS = frozenset({
    "security.W005",
    "security.W021",
})


def evaluate_security(settings, findings, provision_mode):
    failures = []

    required = {
        "DEBUG": False,
        "SECURE_SSL_REDIRECT": True,
        "SESSION_COOKIE_SECURE": True,
        "CSRF_COOKIE_SECURE": True,
        "SECURE_CONTENT_TYPE_NOSNIFF": True,
        "X_FRAME_OPTIONS": "DENY",
        "SECURE_PROXY_SSL_HEADER": (
            "HTTP_X_FORWARDED_PROTO",
            "https",
        ),
    }

    for name, expected in required.items():
        actual = getattr(settings, name, None)

        if actual != expected:
            failures.append(name)

    hsts = getattr(settings, "SECURE_HSTS_SECONDS", 0)

    if not isinstance(hsts, int) or hsts < 31536000:
        failures.append("SECURE_HSTS_SECONDS")

    if provision_mode == "CREATE_VERIFIED_SUPERADMIN":
        failures.append("SUPERADMIN_PROVISIONING_ENABLED")

    accepted = []

    for finding in findings:

        if (
            finding.id in ACCEPTED_WARNINGS
            and finding.level == 30
        ):
            accepted.append(finding.id)

        elif finding.level >= 30:
            failures.append(
                finding.id or "UNIDENTIFIED_DJANGO_FINDING"
            )

    return failures, accepted


def main():
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root))

    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"

    import django

    django.setup()

    from django.conf import settings
    from django.core.checks import run_checks

    findings = run_checks(
        include_deployment_checks=True
    )

    failures, accepted = evaluate_security(
        settings,
        findings,
        os.environ.get(
            "DECODE_SUPERADMIN_PROVISION",
            "",
        ),
    )

    print("=== DeCode production security verification ===")

    for warning in accepted:
        print(
            f"ACCEPTED WARNING: {warning}"
        )

    for failure in failures:
        print(
            f"SECURITY FAILURE: {failure}",
            file=sys.stderr,
        )

    print(
        "Accepted deployment warnings:",
        len(accepted),
    )

    print(
        "Blocking security findings:",
        len(failures),
    )

    if failures:
        print(
            "Production security gate: FAILED",
            file=sys.stderr,
        )
        return 1

    print("Production security gate: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
