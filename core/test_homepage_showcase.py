from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase, SimpleTestCase
from django.urls import resolve, reverse


FEATURES = (
    "profiles",
    "connections",
    "projects",
    "workspace",
    "community",
    "direct",
    "group",
    "floating",
    "github",
    "notifications",
    "support",
    "security",
)

FEATURE_ROUTES = {
    "profiles": "profiles:directory",
    "connections": "connections:dashboard",
    "projects": "projects:directory",
    "workspace": "projects:mine",
    "community": "community:feed",
    "direct": "chat:inbox",
    "group": "chat:group_list",
    "floating": "chat:inbox",
    "github": "github_integration:dashboard",
    "notifications": "notifications:center",
    "support": "support:contact",
    "security": "core:community_guidelines",
}

PUBLIC_ROUTES = (
    "accounts:register",
    "accounts:login",
    "core:community_guidelines",
    "core:privacy",
    "core:terms",
)

BASE = Path(settings.BASE_DIR)

TEMPLATE = BASE / "templates/core/home.html"
CSS = BASE / "static/css/decode-home.css"
JS = BASE / "static/js/decode-home.js"


class ShowcaseHTMLParser(HTMLParser):

    def __init__(self, html):
        super().__init__(convert_charrefs=True)

        self.ids = []
        self.links = []
        self.scripts = []
        self.stylesheets = []
        self.features = {}
        self.current_feature = None
        self.previews = []
        self.explanations = []
        self.motion_elements = []
        self.canvas_ids = []
        self.buttons = []

        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = attributes.get("class", "").split()
        element_id = attributes.get("id")

        if element_id:
            self.ids.append(element_id)

        if tag == "article" and "ds-showcase" in classes:
            self.current_feature = element_id

            self.features[element_id] = {
                "links": [],
                "order": [],
                "attributes": attributes,
            }

        if tag == "a" and "href" in attributes:
            href = attributes["href"]
            self.links.append(href)

            if self.current_feature:
                self.features[self.current_feature]["links"].append(
                    href
                )

        if tag == "script" and attributes.get("src"):
            self.scripts.append(attributes["src"])

        if (
            tag == "link"
            and attributes.get("rel") == "stylesheet"
        ):
            self.stylesheets.append(
                attributes.get("href", "")
            )

        if "ds-preview" in classes:
            self.previews.append(attributes)

            if self.current_feature:
                self.features[self.current_feature]["order"].append(
                    "preview"
                )

        if "ds-explanation" in classes:
            self.explanations.append(attributes)

            if self.current_feature:
                self.features[self.current_feature]["order"].append(
                    "explanation"
                )

        if "data-dx-motion" in attributes:
            self.motion_elements.append(attributes)

        if tag == "canvas":
            self.canvas_ids.append(element_id)

        if tag == "button":
            self.buttons.append(attributes)

    def handle_endtag(self, tag):
        if tag == "article" and self.current_feature:
            self.current_feature = None


class HomepageShowcaseTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            email="homepage-regression@example.com",
            password="HomepageTestPassword#2026",
            is_email_verified=True,
        )

    def get_homepage(self, authenticated=False):
        if authenticated:
            self.client.force_login(self.user)

        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.status_code, 200)

        self.assertTemplateUsed(
            response,
            "core/home.html",
        )

        parser = ShowcaseHTMLParser(
            response.content.decode(response.charset)
        )

        return response, parser

    def test_anonymous_homepage_returns_success(self):
        self.get_homepage()

    def test_authenticated_homepage_returns_success(self):
        self.get_homepage(authenticated=True)

    def test_anonymous_homepage_has_twelve_features(self):
        _, parser = self.get_homepage()

        self.assertEqual(len(parser.features), 12)

    def test_authenticated_homepage_has_twelve_features(self):
        _, parser = self.get_homepage(authenticated=True)

        self.assertEqual(len(parser.features), 12)

    def test_all_expected_feature_identities_exist(self):
        _, parser = self.get_homepage()

        self.assertEqual(
            set(parser.features),
            {f"feature-{name}" for name in FEATURES},
        )

    def test_all_twelve_preview_interfaces_exist(self):
        _, parser = self.get_homepage()

        self.assertEqual(len(parser.previews), 12)

    def test_all_twelve_explanations_exist(self):
        _, parser = self.get_homepage()

        self.assertEqual(len(parser.explanations), 12)

    def test_preview_precedes_explanation_in_each_feature(self):
        _, parser = self.get_homepage()

        for name in FEATURES:
            with self.subTest(feature=name):
                self.assertEqual(
                    parser.features[
                        f"feature-{name}"
                    ]["order"],
                    ["preview", "explanation"],
                )

    def test_decorative_previews_are_accessibility_hidden(self):
        _, parser = self.get_homepage()

        for preview in parser.previews:
            self.assertEqual(
                preview.get("aria-hidden"),
                "true",
            )

    def test_each_feature_has_unique_preview_class(self):
        _, parser = self.get_homepage()

        for name in FEATURES:
            with self.subTest(feature=name):
                self.assertEqual(
                    sum(
                        f"ds-preview-{name}"
                        in item.get("class", "").split()
                        for item in parser.previews
                    ),
                    1,
                )

    def test_hero_network_canvas_exists_once(self):
        _, parser = self.get_homepage()

        self.assertEqual(
            parser.canvas_ids.count("dx-network"),
            1,
        )

    def test_animation_control_is_a_button(self):
        _, parser = self.get_homepage()

        buttons = [
            item for item in parser.buttons
            if item.get("id") == "dx-motion-toggle"
        ]

        self.assertEqual(len(buttons), 1)

    def test_motion_control_has_accessible_state(self):
        response, parser = self.get_homepage()

        button = next(
            item for item in parser.buttons
            if item.get("id") == "dx-motion-toggle"
        )

        # The server renders a hidden progressive-enhancement
        # control. JavaScript initializes its runtime state.
        self.assertEqual(button.get("type"), "button")
        self.assertIn("hidden", button)

        self.assertContains(
            response,
            "Pause animations",
        )

        js = JS.read_text(encoding="utf-8-sig")

        self.assertIn(
            'toggle.setAttribute("aria-pressed", String(paused));',
            js,
        )

        self.assertIn('"Pause animations"', js)
        self.assertIn('"Resume animations"', js)
        self.assertIn('"Reduced motion enabled"', js)

        self.assertIn(
            "toggle.disabled = preference.matches;",
            js,
        )

        self.assertIn("toggle.hidden = false;", js)

        self.assertIn(
            'toggle.addEventListener("click",',
            js,
        )

        self.assertIn("paused = !paused;", js)

        self.assertIn(
            'preference.addEventListener("change",',
            js,
        )

        # Actual state transitions require browser execution.
        # This test verifies the server and source contract only.

    def test_each_showcase_has_motion_observer_marker(self):
        _, parser = self.get_homepage()

        for feature in parser.features.values():
            self.assertIn(
                "data-dx-motion",
                feature["attributes"],
            )

    def test_anonymous_page_has_no_duplicate_ids(self):
        _, parser = self.get_homepage()

        duplicates = [
            name for name, count
            in Counter(parser.ids).items()
            if count > 1
        ]

        self.assertEqual(duplicates, [])

    def test_authenticated_page_has_no_duplicate_ids(self):
        _, parser = self.get_homepage(authenticated=True)

        duplicates = [
            name for name, count
            in Counter(parser.ids).items()
            if count > 1
        ]

        self.assertEqual(duplicates, [])

    def test_anonymous_registration_link_exists(self):
        _, parser = self.get_homepage()

        self.assertIn(
            reverse("accounts:register"),
            parser.links,
        )

    def test_anonymous_login_link_exists(self):
        _, parser = self.get_homepage()

        self.assertIn(
            reverse("accounts:login"),
            parser.links,
        )

    def test_authenticated_feature_destinations(self):
        _, parser = self.get_homepage(authenticated=True)

        for feature, route in FEATURE_ROUTES.items():
            with self.subTest(feature=feature):
                self.assertIn(
                    reverse(route),
                    parser.features[
                        f"feature-{feature}"
                    ]["links"],
                )

    def test_anonymous_feature_links_have_valid_destinations(self):
        _, parser = self.get_homepage()

        allowed = {
            reverse(route)
            for route in FEATURE_ROUTES.values()
        }

        allowed.update(
            reverse(route)
            for route in PUBLIC_ROUTES
        )

        for name, feature in parser.features.items():
            with self.subTest(feature=name):
                self.assertTrue(feature["links"])

                for href in feature["links"]:
                    self.assertIn(href, allowed)

    def test_legal_links_exist_for_anonymous_users(self):
        _, parser = self.get_homepage()

        for route in (
            "core:community_guidelines",
            "core:privacy",
            "core:terms",
        ):
            self.assertIn(
                reverse(route),
                parser.links,
            )

    def test_legal_links_exist_for_authenticated_users(self):
        _, parser = self.get_homepage(authenticated=True)

        for route in (
            "core:community_guidelines",
            "core:privacy",
            "core:terms",
        ):
            self.assertIn(
                reverse(route),
                parser.links,
            )

    def test_anonymous_internal_fragments_resolve(self):
        _, parser = self.get_homepage()

        for href in parser.links:
            if href.startswith("#") and len(href) > 1:
                self.assertIn(href[1:], parser.ids)

    def test_authenticated_internal_fragments_resolve(self):
        _, parser = self.get_homepage(authenticated=True)

        for href in parser.links:
            if href.startswith("#") and len(href) > 1:
                self.assertIn(href[1:], parser.ids)

    def test_homepage_stylesheet_is_included(self):
        _, parser = self.get_homepage()

        self.assertTrue(
            any(
                "decode-home.css" in url
                for url in parser.stylesheets
            )
        )

    def test_homepage_javascript_is_included(self):
        _, parser = self.get_homepage()

        self.assertTrue(
            any(
                "decode-home.js" in url
                for url in parser.scripts
            )
        )

    def test_no_javascript_url_links(self):
        _, parser = self.get_homepage()

        for href in parser.links:
            self.assertFalse(
                href.strip().lower().startswith(
                    "javascript:"
                )
            )

    def test_product_demonstrations_are_labelled(self):
        response, _ = self.get_homepage()

        self.assertContains(
            response,
            "Illustrative product demonstration",
            count=12,
        )

    def test_old_generic_preview_cards_are_absent(self):
        response, _ = self.get_homepage()

        self.assertNotContains(
            response,
            'class="dx-feature dx-glass"',
        )

    def test_old_generic_animation_frames_are_absent(self):
        response, _ = self.get_homepage()

        self.assertNotContains(
            response,
            'class="dx-frame dx-frame-',
        )


class HomepageSourceSecurityTests(SimpleTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.template = TEMPLATE.read_text(
            encoding="utf-8-sig"
        )

        cls.css = CSS.read_text(
            encoding="utf-8-sig"
        )

        cls.js = JS.read_text(
            encoding="utf-8-sig"
        )

    def test_homepage_named_routes_reverse_and_resolve(self):
        names = set(re.findall(
            r"""{%\s*url\s+['"]([^'"]+)['"]""",
            self.template,
        ))

        self.assertTrue(names)

        for name in names:
            with self.subTest(route=name):
                self.assertIsNotNone(
                    resolve(reverse(name))
                )

    def test_homepage_css_is_discoverable(self):
        self.assertTrue(
            finders.find("css/decode-home.css")
        )

    def test_homepage_js_is_discoverable(self):
        self.assertTrue(
            finders.find("js/decode-home.js")
        )

    def test_official_logo_is_discoverable(self):
        self.assertTrue(
            finders.find("images/decode-mark.svg")
        )

    def test_no_inline_event_handlers(self):
        self.assertIsNone(
            re.search(
                r"\son[a-z]+\s*=",
                self.template,
                re.I,
            )
        )

    def test_no_inline_style_attributes(self):
        self.assertIsNone(
            re.search(
                r"\sstyle\s*=",
                self.template,
                re.I,
            )
        )

    def test_no_inline_script_blocks(self):
        self.assertIsNone(
            re.search(
                r"<script\b(?![^>]*\bsrc\s*=)[^>]*>",
                self.template,
                re.I,
            )
        )

    def test_no_unsafe_dom_operations(self):
        for pattern in (
            "innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "document.write",
            "eval(",
            "new Function(",
        ):
            with self.subTest(pattern=pattern):
                self.assertNotIn(pattern, self.js)

    def test_no_fetch_calls(self):
        self.assertIsNone(
            re.search(r"\bfetch\s*\(", self.js)
        )

    def test_no_xml_http_request_calls(self):
        self.assertNotIn("XMLHttpRequest", self.js)

    def test_no_websocket_calls(self):
        self.assertIsNone(
            re.search(r"\bWebSocket\s*\(", self.js)
        )

    def test_no_external_template_assets(self):
        self.assertIsNone(
            re.search(
                r"""(?:src|href)\s*=\s*["']https?://""",
                self.template,
                re.I,
            )
        )

    def test_no_external_css_imports(self):
        self.assertIsNone(
            re.search(
                r"""@import\s+(?:url\s*\()?["']?https?://""",
                self.css,
                re.I,
            )
        )

    def test_signature_palette_is_preserved(self):
        for color in (
            "#080D19",
            "#0D1526",
            "#172238",
            "#6366F1",
            "#22D3EE",
            "#8B5CF6",
        ):
            with self.subTest(color=color):
                self.assertIn(
                    color.lower(),
                    self.css.lower(),
                )

    def test_reduced_motion_policy_exists(self):
        self.assertIn(
            "prefers-reduced-motion",
            self.css,
        )

    def test_global_pause_policy_exists(self):
        self.assertIn("dx-paused", self.css)
        self.assertIn("dx-paused", self.js)

    def test_offscreen_pause_policy_exists(self):
        self.assertIn("dx-offscreen", self.css)

        self.assertIn(
            "animation-play-state: paused",
            self.css,
        )

    def test_hero_visibility_observation_exists(self):
        self.assertIn(
            "rootObserver.observe(hero);",
            self.js,
        )

    def test_intersection_observer_configuration_exists(self):
        self.assertIn(
            "IntersectionObserver",
            self.js,
        )

    def test_split_showcase_policy_exists(self):
        self.assertIn(
            "DECODE SPLIT FEATURE SHOWCASE",
            self.css,
        )

    def test_hero_background_motion_policy_exists(self):
        self.assertIn(
            "DECODE HERO ONLY MOTION",
            self.css,
        )

    def test_mobile_layout_configuration_exists(self):
        self.assertIn(
            "grid-template-columns: minmax(0,1fr)",
            self.css,
        )

    def test_protected_upload_example_has_scope_label(self):
        self.assertIn(
            "Malware-protected route",
            self.template,
        )

    def test_community_gif_example_is_illustrative(self):
        self.assertIn(
            "Illustrative GIF comment",
            self.template,
        )
