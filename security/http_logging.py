import http.client


SENSITIVE_HTTP_LOGGERS = (
    "requests",
    "urllib3",
    "urllib3.connectionpool",
    "requests.packages.urllib3",
    "requests.packages.urllib3.connectionpool",
    "boto3",
    "botocore",
    "s3transfer",
)


def build_http_logging_config():
    http.client.HTTPConnection.debuglevel = 0
    http.client.HTTPSConnection.debuglevel = 0

    return {
        "version": 1,
        "disable_existing_loggers": False,
        "handlers": {
            "decode_sensitive_http_discard": {
                "class": "logging.NullHandler",
            },
        },
        "loggers": {
            name: {
                "handlers": [
                    "decode_sensitive_http_discard",
                ],
                "level": "WARNING",
                "propagate": False,
            }
            for name in SENSITIVE_HTTP_LOGGERS
        },
    }
