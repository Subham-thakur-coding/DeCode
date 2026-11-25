"""
DeCode platform-wide Content Security Policy regression tests.

These tests protect the enforced CSP and detect common
incompatible frontend patterns before a release.

No database, network connection or Django initialization
is required.
"""

import ast
import re
import unittest
from pathlib import Path
from html.parser import HTMLParser

from config.security_headers import SecurityHeadersMiddleware


ROOT = Path(__file__).resolve().parents[1]

EMAIL_TEMPLATE = (
    ROOT / "templates/accounts/verification_email.html"
)

STATIC_ASSETS = (
    "community/feed.js",
    "community/post-detail.js",
    "workspace/resource-form.css",
    "workspace/task-form.css",
    "workspace/kanban.js",
    "workspace/kanban.css",
    "security/decode-csp-compatibility.css",
    "security/decode-confirmations.js",
)

EXPECTED_POLICY = (
    "default-src 'self'; "
    "base-uri 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'self' https://github.com; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data: https:; "
    "font-src 'self' data:; "
    "connect-src 'self' https: wss:"
)

EXCLUDED_DIRECTORIES = {
    ".git", ".venv", "venv", "node_modules",
    "__pycache__", "staticfiles", "media",
    "private_media", "private_workspace_media",
    "deployment", "runtime", "backups",
    "backup", "dist", "build",
}


def application_templates():
    roots = [ROOT / "templates"]

    for directory in ROOT.iterdir():
        if (
            directory.is_dir()
            and not directory.is_symlink()
            and not directory.name.startswith(".")
            and directory.name.lower()
                not in EXCLUDED_DIRECTORIES
        ):
            candidate = directory / "templates"

            if candidate.is_dir():
                roots.append(candidate)

    files = set()

    for directory in roots:
        files.update(directory.rglob("*.html"))
        files.update(directory.rglob("*.htm"))

    return sorted(
        path for path in files
        if path != EMAIL_TEMPLATE
    )


class CSPHTMLInspector(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.findings = []

    def report(self, message):
        line, column = self.getpos()
        self.findings.append(
            f"Line {line}, column {column}: {message}"
        )

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)

        if tag == "script":
            script_type = (
                attributes.get("type") or ""
            ).strip().lower()

            if (
                not attributes.get("src")
                and script_type != "application/json"
            ):
                self.report("Inline executable script")

        if tag == "style":
            self.report("Inline style block")

        for name, value in attrs:
            name = name.lower()
            value = value or ""

            if name == "style":
                self.report("Inline style attribute")

            if name.startswith("on") and len(name) > 2:
                self.report(
                    f"Inline event handler: {name}"
                )

            if name in {
                "href", "src", "action",
                "formaction", "xlink:href",
            }:
                normalized = re.sub(
                    r"[\x00-\x20]+", "", value
                ).lower()

                if normalized.startswith("javascript:"):
                    self.report("JavaScript URL")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


class CSPRegressionTests(unittest.TestCase):

    def test_01_policy_matches_approved_baseline(self):
        self.assertEqual(
            SecurityHeadersMiddleware.POLICY,
            EXPECTED_POLICY,
        )

    def test_02_policy_is_enforced(self):
        middleware = SecurityHeadersMiddleware(
            lambda request: {}
        )

        response = middleware(None)

        self.assertEqual(
            response["Content-Security-Policy"],
            EXPECTED_POLICY,
        )

        self.assertNotIn(
            "Content-Security-Policy-Report-Only",
            response,
        )

    def test_03_no_unsafe_policy_exceptions(self):
        policy = SecurityHeadersMiddleware.POLICY

        self.assertNotIn("'unsafe-inline'", policy)
        self.assertNotIn("'unsafe-eval'", policy)

    def test_04_script_policy_is_restricted(self):
        self.assertIn(
            "script-src 'self';",
            SecurityHeadersMiddleware.POLICY,
        )

    def test_05_style_policy_is_restricted(self):
        self.assertIn(
            "style-src 'self';",
            SecurityHeadersMiddleware.POLICY,
        )

    def test_06_application_templates_are_discovered(self):
        templates = application_templates()

        self.assertGreaterEqual(
            len(templates),
            68,
            "Application template inventory unexpectedly reduced.",
        )

        self.assertIn(
            ROOT / "templates/base.html",
            templates,
        )

    def test_07_templates_have_no_inline_csp_violations(self):
        findings = []

        for path in application_templates():
            source = path.read_text(
                encoding="utf-8-sig"
            )

            # Django comments are not rendered.
            source = re.sub(
                r"{#.*?#}",
                "",
                source,
                flags=re.DOTALL,
            )

            source = re.sub(
                r"{%\s*comment\b.*?%}.*?"
                r"{%\s*endcomment\s*%}",
                "",
                source,
                flags=re.DOTALL,
            )

            parser = CSPHTMLInspector()
            parser.feed(source)
            parser.close()

            for finding in parser.findings:
                findings.append(
                    f"{path.relative_to(ROOT)}: {finding}"
                )

        self.assertFalse(
            findings,
            "\n" + "\n".join(findings),
        )

    def test_08_required_static_assets_exist(self):
        for asset in STATIC_ASSETS:
            with self.subTest(asset=asset):
                path = ROOT / "static" / asset

                self.assertTrue(
                    path.is_file(),
                    f"Missing static asset: {asset}",
                )

                self.assertGreater(
                    path.stat().st_size,
                    0,
                    f"Empty static asset: {asset}",
                )

    def test_09_required_assets_are_referenced(self):
        combined = "\n".join(
            path.read_text(encoding="utf-8-sig")
            for path in application_templates()
        )

        for asset in STATIC_ASSETS:
            with self.subTest(asset=asset):
                self.assertIn(asset, combined)

    def test_10_shared_assets_are_loaded_by_base(self):
        source = (
            ROOT / "templates/base.html"
        ).read_text(encoding="utf-8-sig")

        self.assertIn(
            "security/decode-confirmations.js",
            source,
        )

        self.assertIn(
            "security/decode-csp-compatibility.css",
            source,
        )

    def test_11_destructive_forms_keep_confirmation(self):
        forms = (
            (
                "projects/templates/projects/"
                "project_applications.html",
                "Reject this application?",
            ),
            (
                "projects/templates/projects/"
                "project_detail.html",
                "Cancel this project?",
            ),
            (
                "workspace/templates/workspace/"
                "resource_list.html",
                "Delete this resource permanently?",
            ),
        )

        for relative, message in forms:
            with self.subTest(template=relative):
                source = (
                    ROOT / relative
                ).read_text(encoding="utf-8-sig")

                self.assertIn(
                    f'data-decode-confirm="{message}"',
                    source,
                )

    def test_12_confirmation_handler_is_present(self):
        source = (
            ROOT / "static/security/decode-confirmations.js"
        ).read_text(encoding="utf-8-sig")

        self.assertIn("addEventListener", source)
        self.assertIn("window.confirm", source)
        self.assertIn("event.preventDefault()", source)
        self.assertIn("dataset.decodeConfirm", source)

    def test_13_moderation_widgets_have_no_inline_style(self):
        path = ROOT / "moderation/forms.py"

        source = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(source)

        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                for key in node.keys:
                    if isinstance(key, ast.Constant):
                        self.assertNotEqual(
                            key.value,
                            "style",
                            "Inline moderation widget style detected.",
                        )

        self.assertIn("decode-report-select", source)

    def test_14_static_scripts_avoid_unsafe_execution(self):
        patterns = (
            r"\beval\s*\(",
            r"\bnew\s+Function\s*\(",
            r"""setAttribute\s*\(\s*["']on[a-z]+["']""",
            r"""setAttribute\s*\(\s*["']style["']""",
        )

        for asset in STATIC_ASSETS:
            if not asset.endswith(".js"):
                continue

            source = (
                ROOT / "static" / asset
            ).read_text(encoding="utf-8-sig")

            for pattern in patterns:
                with self.subTest(asset=asset, pattern=pattern):
                    self.assertIsNone(
                        re.search(
                            pattern,
                            source,
                            re.IGNORECASE,
                        )
                    )

    def test_15_email_template_is_preserved(self):
        self.assertTrue(EMAIL_TEMPLATE.is_file())

        self.assertNotIn(
            EMAIL_TEMPLATE,
            application_templates(),
        )

    def test_16_inspector_detects_inline_scripts(self):
        parser = CSPHTMLInspector()
        parser.feed("<script>alert(1)</script>")

        self.assertTrue(parser.findings)

    def test_17_inspector_detects_inline_styles(self):
        parser = CSPHTMLInspector()
        parser.feed(
            '<style>body{color:red}</style>'
            '<div style="color:red"></div>'
        )

        self.assertEqual(len(parser.findings), 2)

    def test_18_inspector_detects_inline_events(self):
        parser = CSPHTMLInspector()
        parser.feed(
            '<button onclick="alert(1)">Test</button>'
        )

        self.assertTrue(parser.findings)

    def test_19_inspector_detects_javascript_urls(self):
        parser = CSPHTMLInspector()
        parser.feed(
            '<a href="javascript:alert(1)">Test</a>'
        )

        self.assertTrue(parser.findings)

    def test_20_inspector_allows_external_assets(self):
        parser = CSPHTMLInspector()
        parser.feed(
            '<script src="/static/example.js"></script>'
            '<link rel="stylesheet" href="/static/example.css">'
            '<script type="application/json">{"id":1}</script>'
        )

        self.assertFalse(parser.findings)