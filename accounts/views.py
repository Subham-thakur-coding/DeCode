import logging
from hashlib import sha256

from django import forms
from django.core.cache import cache
from django.views.decorators.csrf import csrf_protect

from django.template.loader import render_to_string
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth import get_user_model
from .verification_tokens import email_verification_token_generator
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.http import HttpResponse, HttpResponseServerError
from django.core.exceptions import ValidationError
from allauth.account.adapter import get_adapter
from allauth.core import ratelimit
from allauth.core.internal.ratelimit import respond_429
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.views.decorators.http import require_http_methods, require_POST

from .forms import RegisterForm

User = get_user_model()

logger = logging.getLogger(__name__)


def send_verification_email(request, user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = email_verification_token_generator.make_token(user)

    verification_url = request.build_absolute_uri(
        reverse(
            "accounts:verify_email",
            kwargs={"uidb64": uid, "token": token},
        )
    )

    subject = "Verify your DeCode email address"

    message = (
        f"Hello {user.first_name},\n\n"
        "Welcome to DeCode!\n\n"
        "Please verify your email address using this link:\n\n"
        f"{verification_url}\n\n"
        "If you did not create this account, ignore this email.\n\n"
        "Connect. Collaborate. Create.\n"
        "DeCode - A NetVibe Product"
    )

    html_message = render_to_string(
        "accounts/verification_email.html",
        {
            "first_name": user.first_name,
            "verification_url": verification_url,
        },
    )

    send_mail(
        subject,
        message,
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
        fail_silently=False,
        html_message=html_message,
    )

@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.user.is_authenticated:
        return redirect("core:home")

    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")
        remember_me = request.POST.get("remember_me") == "on"

        try:
            if not ratelimit.consume(
                request,
                action="login",
            ):
                return respond_429(request)

            user = get_adapter(request).authenticate(
                request,
                username=email,
                password=password,
            )

        except ValidationError as exc:
            if any(
                error.code == "too_many_login_attempts"
                for error in exc.error_list
            ):
                return respond_429(request)

            logger.exception(
                "Unexpected login validation error"
            )
            return HttpResponseServerError(
                "Sign-in is temporarily unavailable. Please try again later."
            )

        except Exception:
            logger.exception(
                "Login authentication or rate-limit infrastructure unavailable"
            )
            return HttpResponseServerError(
                "Sign-in is temporarily unavailable. Please try again later."
            )

        if user is None or not user.is_active:
            messages.error(
                request,
                "Invalid email address or password.",
            )
            return render(
                request,
                "accounts/login.html",
                {"email": email},
            )

        # Existing superusers retain admin access.
        if not user.is_email_verified and not user.is_superuser:
            messages.error(
                request,
                "Please verify your email address before signing in.",
            )
            return render(
                request,
                "accounts/login.html",
                {"email": email},
            )

        login(
            request,
            user,
            backend=getattr(
                user,
                "backend",
                "django.contrib.auth.backends.ModelBackend",
            ),
        )

        request.session.set_expiry(
            1209600 if remember_me else 0
        )

        messages.success(
            request,
            "Welcome back to DeCode!",
        )

        return redirect("core:home")

    return render(request, "accounts/login.html")


@require_http_methods(["GET", "POST"])
def register_view(request):
    if request.user.is_authenticated:
        return redirect("core:home")

    if request.method == "POST":
        form = RegisterForm(request.POST)

        if form.is_valid():
            try:
                with transaction.atomic():
                    user = form.save()
                    send_verification_email(request, user)

            except IntegrityError:
                form.add_error(
                    "email",
                    "An account with this email already exists.",
                )

            except Exception as exc:
                logger.error(
                    "DeCode registration failed: exception_type=%s",
                    type(exc).__name__,
                )
                form.add_error(
                    None,
                    "Registration could not be completed. Please try again.",
                )

            else:
                messages.success(
                    request,
                    "Account created! Check your email verification link.",
                )
                return redirect("accounts:login")

    else:
        form = RegisterForm()

    return render(
        request,
        "accounts/register.html",
        {"form": form},
    )



GENERIC_VERIFICATION_RESEND_MESSAGE = (
    "If an eligible unverified account exists for this "
    "email address, a verification link will be sent."
)


class ResendVerificationForm(forms.Form):
    email = forms.EmailField(max_length=254)

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


def _verification_page(request, template, context=None, status=200):
    response = render(
        request,
        template,
        context or {},
        status=status,
    )
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "same-origin"
    return response


def _invalid_verification_link(request):
    return _verification_page(
        request,
        "accounts/verification_unavailable.html",
        status=400,
    )


@require_http_methods(["GET", "POST"])
@csrf_protect
def resend_verification_view(request):
    if request.method == "GET":
        return _verification_page(
            request,
            "accounts/resend_verification.html",
            {"form": ResendVerificationForm()},
        )

    form = ResendVerificationForm(request.POST)

    if not form.is_valid():
        return _verification_page(
            request,
            "accounts/resend_verification.html",
            {"form": form},
            status=400,
        )

    email = form.cleaned_data["email"]

    email_key = sha256(
        email.encode("utf-8")
    ).hexdigest()

    remote_addr = request.META.get(
        "REMOTE_ADDR", "unknown"
    )

    ip_key = sha256(
        remote_addr.encode("utf-8")
    ).hexdigest()

    try:
        ip_allowed = cache.add(
            f"accounts:verification-resend:ip:{ip_key}",
            "1",
            timeout=10,
        )

        if not ip_allowed:
            response = _verification_page(
                request,
                "accounts/resend_verification.html",
                {
                    "form": form,
                    "notice": (
                        "Please wait before trying again."
                    ),
                },
                status=429,
            )
            response["Retry-After"] = "10"
            return response

        email_allowed = cache.add(
            f"accounts:verification-resend:email:{email_key}",
            "1",
            timeout=60,
        )

    except Exception:
        logger.error(
            "Account verification resend throttle unavailable."
        )
        return _verification_page(
            request,
            "accounts/resend_verification.html",
            {
                "form": form,
                "notice": (
                    "Verification requests are temporarily "
                    "unavailable. Please try again later."
                ),
            },
            status=503,
        )

    if email_allowed:
        try:
            user = User.objects.filter(
                email__iexact=email,
                is_active=True,
                is_email_verified=False,
                is_staff=False,
                is_superuser=False,
            ).first()

            if user is not None:
                send_verification_email(request, user)

        except Exception as exc:
            logger.error(
                "Account verification resend failed: "
                "exception_type=%s",
                type(exc).__name__,
            )

    return _verification_page(
        request,
        "accounts/resend_verification.html",
        {
            "request_received": True,
            "notice": GENERIC_VERIFICATION_RESEND_MESSAGE,
        },
    )


@require_http_methods(["GET", "POST"])
def verify_email_view(request, uidb64, token):
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None

    if user is None:
        return _invalid_verification_link(request)

    if user.is_email_verified:
        messages.info(request, "Email already verified.")
        return redirect("accounts:login")

    if not email_verification_token_generator.check_token(user, token):
        return _invalid_verification_link(request)

    if request.method == "GET":
        response = render(
            request,
            "accounts/verify_email_confirm.html",
            {"email": user.email},
        )
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "same-origin"
        return response

    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user.pk)

        if user.is_email_verified:
            messages.info(request, "Email already verified.")
            return redirect("accounts:login")

        if not email_verification_token_generator.check_token(user, token):
            return _invalid_verification_link(request)

        user.is_email_verified = True
        user.save(update_fields=["is_email_verified"])

    messages.success(
        request,
        "Email verified successfully! You can now sign in.",
    )
    return redirect("accounts:login")


@require_POST
def logout_view(request):
    logout(request)

    messages.success(
        request,
        "You have successfully signed out of DeCode.",
    )

    return redirect("accounts:login")