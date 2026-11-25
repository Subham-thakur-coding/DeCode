"""
DeCode v1.0.1 security headers.

The Content Security Policy is enforced. Frontend scripts and
styles must comply with the policy without unsafe-inline or
unsafe-eval exceptions.
"""


class SecurityHeadersMiddleware:
    POLICY = (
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

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        if (
            "Content-Security-Policy" not in response
            and "Content-Security-Policy-Report-Only"
            not in response
        ):
            response["Content-Security-Policy"] = (
                self.POLICY
            )

        return response
