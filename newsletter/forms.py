
from django import forms
from django.core.validators import validate_email
from django.core.exceptions import ValidationError


class NewsletterSubscriptionForm(forms.Form):
    """
    Validate email addresses submitted through the
    NetVibe ecosystem newsletter subscription form.
    """

    email = forms.EmailField(
        max_length=254,
        required=True,
        widget=forms.EmailInput(
            attrs={
                "type": "email",
                "autocomplete": "email",
                "placeholder": "Enter your email address",
                "aria-label": "Email address",
                "maxlength": "254",
            }
        ),
    )

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()

        try:
            validate_email(email)
        except ValidationError:
            raise forms.ValidationError(
                "Please enter a valid email address.",
                code="invalid_email",
            )

        return email
