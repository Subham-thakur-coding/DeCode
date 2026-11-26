from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from community.gif_policy import validate_gif_url


class KlipyGifPolicyTests(SimpleTestCase):

    def test_klipy_https_gif_allowed(self):
        validate_gif_url(
            "https://static.klipy.com/example/test.gif"
        )

    def test_existing_tenor_reference_preserved(self):
        validate_gif_url(
            "https://media.tenor.com/example/test.gif"
        )

    def test_http_rejected(self):
        with self.assertRaises(ValidationError):
            validate_gif_url(
                "http://static.klipy.com/example/test.gif"
            )

    def test_fake_subdomain_rejected(self):
        with self.assertRaises(ValidationError):
            validate_gif_url(
                "https://static.klipy.com.example.org/test.gif"
            )

    def test_credentials_rejected(self):
        with self.assertRaises(ValidationError):
            validate_gif_url(
                "https://user@static.klipy.com/test.gif"
            )

    def test_non_gif_rejected(self):
        with self.assertRaises(ValidationError):
            validate_gif_url(
                "https://static.klipy.com/test.html"
            )

    def test_query_string_rejected(self):
        with self.assertRaises(ValidationError):
            validate_gif_url(
                "https://static.klipy.com/test.gif?x=1"
            )

    def test_fragment_rejected(self):
        with self.assertRaises(ValidationError):
            validate_gif_url(
                "https://static.klipy.com/test.gif#example"
            )

    def test_custom_port_rejected(self):
        with self.assertRaises(ValidationError):
            validate_gif_url(
                "https://static.klipy.com:8443/test.gif"
            )

    def test_path_traversal_rejected(self):
        with self.assertRaises(ValidationError):
            validate_gif_url(
                "https://static.klipy.com/a/../test.gif"
            )
