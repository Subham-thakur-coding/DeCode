"""
Purpose-isolated email verification tokens.

Password reset continues to use Django's default generator.
"""

from django.contrib.auth.tokens import PasswordResetTokenGenerator


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    key_salt = "decode.accounts.EmailVerificationTokenGenerator.v1"

    def _make_hash_value(self, user, timestamp):
        base = super()._make_hash_value(user, timestamp)

        return (
            f"{base}|email-verification|"
            f"{int(user.is_email_verified)}"
        )

    def check_token(self, user, token):
        if user is None or user.is_email_verified:
            return False

        return super().check_token(user, token)


email_verification_token_generator = (
    EmailVerificationTokenGenerator()
)
