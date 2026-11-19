
import logging
from pathlib import Path

from django.http import FileResponse, Http404
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.shortcuts import (
    get_object_or_404,
    redirect,
    render,
)
from django.views.decorators.http import require_http_methods

from .forms import BugReportForm, ContactRequestForm
from .models import BugReport


logger = logging.getLogger(__name__)


# ==========================================================
# CONTACT US CONFIGURATION
# ==========================================================

CONTACT_RATE_LIMIT = 3
CONTACT_RATE_WINDOW = 60 * 60


def get_contact_rate_key(request):
    """
    Use the authenticated user ID or direct client IP.

    Do not trust X-Forwarded-For unless a trusted
    reverse proxy has been configured.
    """
    if request.user.is_authenticated:
        return f"support:contact:user:{request.user.pk}"

    client_ip = request.META.get(
        "REMOTE_ADDR",
        "unknown",
    )

    return f"support:contact:ip:{client_ip}"


# ==========================================================
# CONTACT US VIEWS
# ==========================================================


@require_http_methods(["GET", "POST"])
def contact(request):
    if request.method == "POST":
        form = ContactRequestForm(request.POST)

        if form.is_valid():
            rate_key = get_contact_rate_key(request)
            counter_key = f"{rate_key}:count"

            if cache.add(
                counter_key,
                1,
                CONTACT_RATE_WINDOW,
            ):
                current_count = 1
            else:
                try:
                    current_count = cache.incr(counter_key)
                except ValueError:
                    cache.set(
                        counter_key,
                        1,
                        CONTACT_RATE_WINDOW,
                    )
                    current_count = 1

            if current_count > CONTACT_RATE_LIMIT:
                logger.warning(
                    "Contact form rate limit exceeded for %s",
                    rate_key,
                )

                form.add_error(
                    None,
                    "Too many requests. Please try again later.",
                )

                return render(
                    request,
                    "support/contact.html",
                    {"form": form},
                    status=429,
                )

            contact_request = form.save(
                commit=False,
            )

            if request.user.is_authenticated:
                contact_request.user = request.user

            contact_request.save()

            return redirect(
                "support:contact_success"
            )

    else:
        initial = {}

        if request.user.is_authenticated:
            user = request.user

            initial["email"] = (
                getattr(user, "email", "") or ""
            )

            full_name = ""

            if hasattr(user, "get_full_name"):
                full_name = user.get_full_name()

            if not full_name:
                full_name = (
                    getattr(user, "username", "") or ""
                )

            initial["name"] = full_name

        form = ContactRequestForm(
            initial=initial,
        )

    return render(
        request,
        "support/contact.html",
        {"form": form},
    )


@require_http_methods(["GET"])
def contact_success(request):
    return render(
        request,
        "support/contact_success.html",
    )


# ==========================================================
# BUG REPORT CONFIGURATION
# ==========================================================

BUG_REPORT_RATE_LIMIT = 5
BUG_REPORT_RATE_WINDOW = 60 * 60


# ==========================================================
# BUG REPORT SUBMISSION
# ==========================================================


@login_required
@require_http_methods(["GET", "POST"])
def submit_bug_report(request):
    if request.method == "POST":
        form = BugReportForm(
            request.POST,
            request.FILES,
        )

        if form.is_valid():
            counter_key = (
                f"support:bug:user:"
                f"{request.user.pk}:count"
            )

            if cache.add(
                counter_key,
                1,
                BUG_REPORT_RATE_WINDOW,
            ):
                current_count = 1
            else:
                try:
                    current_count = cache.incr(
                        counter_key
                    )
                except ValueError:
                    cache.set(
                        counter_key,
                        1,
                        BUG_REPORT_RATE_WINDOW,
                    )
                    current_count = 1

            if current_count > BUG_REPORT_RATE_LIMIT:
                logger.warning(
                    "Bug report rate limit exceeded "
                    "for user %s",
                    request.user.pk,
                )

                form.add_error(
                    None,
                    "Too many bug reports. "
                    "Please try again later.",
                )

                return render(
                    request,
                    "support/bug_report_form.html",
                    {"form": form},
                    status=429,
                )

            bug_report = form.save(
                commit=False,
            )

            bug_report.reporter = request.user
            bug_report.status = BugReport.Status.NEW

            bug_report.save()

            return redirect(
                "support:bug_report_detail",
                tracking_id=bug_report.tracking_id,
            )

    else:
        form = BugReportForm()

    return render(
        request,
        "support/bug_report_form.html",
        {"form": form},
    )


# ==========================================================
# MY BUG REPORTS
# ==========================================================


@login_required
@require_http_methods(["GET"])
def my_bug_reports(request):
    reports = BugReport.objects.filter(
        reporter=request.user,
    ).order_by("-created_at")

    return render(
        request,
        "support/my_bug_reports.html",
        {"reports": reports},
    )


# ==========================================================
# BUG REPORT DETAIL
# ==========================================================


@login_required
@require_http_methods(["GET"])
def bug_report_detail(request, tracking_id):
    report = get_object_or_404(
        BugReport.objects.only(
            "id",
            "tracking_id",
            "reporter_id",
            "title",
            "description",
            "steps_to_reproduce",
            "expected_behavior",
            "actual_behavior",
            "severity",
            "status",
            "created_at",
            "updated_at",
        ),
        tracking_id=tracking_id,
        reporter=request.user,
    )

    return render(
        request,
        "support/bug_report_detail.html",
        {"report": report},
    )


# ==========================================================
# PRIVATE BUG SCREENSHOT ACCESS
# ==========================================================


@login_required
@require_http_methods(["GET"])
def bug_report_screenshot(request, tracking_id):
    """
    Securely serve a private bug-report screenshot.

    Access is permitted to:
    - The developer who submitted the report.
    - An active staff user with permission to view BugReport.

    Other authenticated users receive HTTP 404.
    """

    report = get_object_or_404(
        BugReport.objects.only(
            "id",
            "tracking_id",
            "reporter_id",
            "screenshot",
        ),
        tracking_id=tracking_id,
    )

    is_owner = report.reporter_id == request.user.pk

    is_authorized_admin = (
        request.user.is_active
        and request.user.is_staff
        and request.user.has_perm(
            "support.view_bugreport"
        )
    )

    if not (is_owner or is_authorized_admin):
        raise Http404("Screenshot not found.")

    if not report.screenshot:
        raise Http404("Screenshot not found.")

    storage = report.screenshot.storage
    stored_name = report.screenshot.name

    # Defense in depth: verify that the stored file is
    # inside the configured private screenshot directory.
    try:
        storage_root = Path(storage.location).resolve(
            strict=True
        )
        screenshot_path = Path(
            storage.path(stored_name)
        ).resolve(strict=True)

        if not screenshot_path.is_relative_to(storage_root):
            raise Http404("Screenshot not found.")

        if not screenshot_path.is_file():
            raise Http404("Screenshot not found.")

    except (OSError, ValueError, NotImplementedError):
        raise Http404("Screenshot not found.")

    extension = screenshot_path.suffix.lower()

    content_types = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }

    content_type = content_types.get(extension)

    if content_type is None:
        raise Http404("Screenshot not found.")

    try:
        file_handle = screenshot_path.open("rb")
    except OSError:
        raise Http404("Screenshot not found.")

    response = FileResponse(
        file_handle,
        content_type=content_type,
        as_attachment=True,
        filename=f"{report.tracking_id}{extension}",
    )

    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"

    return response
