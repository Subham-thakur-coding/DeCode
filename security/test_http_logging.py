import http.client
import logging
import logging.config

from django.conf import settings
from django.test import SimpleTestCase

from security.http_logging import (
    SENSITIVE_HTTP_LOGGERS,
    build_http_logging_config,
)


class HttpLoggingSecurityTests(SimpleTestCase):

    def test_logging_configuration_version(self):
        config = build_http_logging_config()
        self.assertEqual(config["version"], 1)

    def test_existing_loggers_not_globally_disabled(self):
        config = build_http_logging_config()
        self.assertFalse(
            config["disable_existing_loggers"]
        )

    def test_sensitive_logger_inventory(self):
        config = build_http_logging_config()
        self.assertEqual(
            set(config["loggers"]),
            set(SENSITIVE_HTTP_LOGGERS),
        )

    def test_sensitive_loggers_do_not_propagate(self):
        config = build_http_logging_config()

        for name in SENSITIVE_HTTP_LOGGERS:
            with self.subTest(logger=name):
                self.assertFalse(
                    config["loggers"][name]["propagate"]
                )

    def test_sensitive_loggers_discard_raw_records(self):
        config = build_http_logging_config()

        for name in SENSITIVE_HTTP_LOGGERS:
            with self.subTest(logger=name):
                self.assertEqual(
                    config["loggers"][name]["handlers"],
                    ["decode_sensitive_http_discard"],
                )

        self.assertEqual(
            config["handlers"][
                "decode_sensitive_http_discard"
            ]["class"],
            "logging.NullHandler",
        )

    def test_verbose_logging_threshold(self):
        config = build_http_logging_config()

        for name in SENSITIVE_HTTP_LOGGERS:
            with self.subTest(logger=name):
                self.assertEqual(
                    config["loggers"][name]["level"],
                    "WARNING",
                )

    def test_http_wire_debugging_disabled(self):
        old_http = http.client.HTTPConnection.debuglevel
        old_https = http.client.HTTPSConnection.debuglevel

        try:
            http.client.HTTPConnection.debuglevel = 1
            http.client.HTTPSConnection.debuglevel = 1

            build_http_logging_config()

            self.assertEqual(
                http.client.HTTPConnection.debuglevel, 0
            )
            self.assertEqual(
                http.client.HTTPSConnection.debuglevel, 0
            )
        finally:
            http.client.HTTPConnection.debuglevel = old_http
            http.client.HTTPSConnection.debuglevel = old_https

    def test_effective_django_logging_configuration(self):
        for name in SENSITIVE_HTTP_LOGGERS:
            with self.subTest(logger=name):
                logger = logging.getLogger(name)

                self.assertFalse(logger.propagate)

                self.assertGreaterEqual(
                    logger.getEffectiveLevel(),
                    logging.WARNING,
                )

                self.assertTrue(logger.handlers)

                self.assertTrue(
                    all(
                        isinstance(
                            handler,
                            logging.NullHandler,
                        )
                        for handler in logger.handlers
                    )
                )

    def test_settings_include_logging_protection(self):
        self.assertEqual(
            set(settings.LOGGING["loggers"]),
            set(SENSITIVE_HTTP_LOGGERS),
        )
