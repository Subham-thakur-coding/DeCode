from allauth.socialaccount.adapter import DefaultSocialAccountAdapter


class DeCodeSocialAccountAdapter(DefaultSocialAccountAdapter):
    """Keep verified GitHub email consistent with DeCode's user flag."""

    def save_user(self, request, sociallogin, form=None):
        user = super().save_user(request, sociallogin, form)

        if sociallogin.account.provider != "github":
            return user

        email = (user.email or "").strip().casefold()

        if not email:
            return user

        verified = any(
            address.verified
            and (address.email or "").strip().casefold() == email
            for address in sociallogin.email_addresses
        )

        if verified and not user.is_email_verified:
            user.is_email_verified = True
            user.save(update_fields=["is_email_verified"])

        return user
