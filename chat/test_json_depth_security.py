
import json

from django.test import SimpleTestCase

from security.bounded_json import (
    MAX_JSON_DEPTH,
    loads_bounded_json,
)


class JsonDepthSecurityTests(SimpleTestCase):

    def test_exact_depth_boundary(self):

        raw = (
            "[" * MAX_JSON_DEPTH
            + "0"
            + "]" * MAX_JSON_DEPTH
        )

        self.assertIsInstance(
            loads_bounded_json(raw),
            list,
        )

    def test_depth_above_boundary(self):

        depth = MAX_JSON_DEPTH + 1

        raw = (
            "[" * depth
            + "0"
            + "]" * depth
        )

        with self.assertRaises(ValueError):
            loads_bounded_json(raw)

    def test_nested_objects_are_bounded(self):

        depth = MAX_JSON_DEPTH + 1

        raw = (
            '{"value":' * depth
            + "0"
            + "}" * depth
        )

        with self.assertRaises(ValueError):
            loads_bounded_json(raw)

    def test_brackets_inside_strings_are_ignored(self):

        payload = {
            "body": "[" * 1000 + "}" * 1000,
        }

        self.assertEqual(
            loads_bounded_json(json.dumps(payload)),
            payload,
        )

    def test_escaped_quotes_and_backslashes(self):

        payload = {
            "body": 'print("hello") \\ [ { ] }',
        }

        self.assertEqual(
            loads_bounded_json(json.dumps(payload)),
            payload,
        )

    def test_utf8_bytes_supported(self):

        payload = {
            "body": "Hello \U0001F600",
        }

        raw = json.dumps(
            payload,
            ensure_ascii=False,
        ).encode("utf-8")

        self.assertEqual(
            loads_bounded_json(raw),
            payload,
        )

    def test_invalid_json_structure_rejected(self):

        for raw in (
            '{"body":',
            '{"body":"unfinished}',
            "[}",
            "]",
            '{"body": invalid}',
        ):

            with self.subTest(raw=raw):

                with self.assertRaises(ValueError):
                    loads_bounded_json(raw)
