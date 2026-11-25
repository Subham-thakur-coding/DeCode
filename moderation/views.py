
import json
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_http_methods

from moderation.enforcement_services import (
    hide_reported_comment,
    hide_reported_post,
    restrict_reported_account,
)
from moderation.forms import ModerationReportForm
from moderation.models import AccountRestriction, ModerationReport
from moderation.permissions import (
    can_manage_moderation,
    require_manage_moderation,
    require_review_report,
    require_review_reports,
)
from moderation.review_services import transition_report
from moderation.services import (
    _require_reporter,
    _resolve_target,
    submit_report,
)


REPORT_TARGET_LABELS = {
    ModerationReport.TargetType.USER: "developer",
    ModerationReport.TargetType.POST: "community post",
    ModerationReport.TargetType.COMMENT: "community comment",
    ModerationReport.TargetType.PROJECT: "project",
    ModerationReport.TargetType.MESSAGE: "chat message",
}


def _get_report_target(user, target_type, target_id):
    """Check target access without revealing inaccessible targets."""
    if target_type not in REPORT_TARGET_LABELS:
        raise Http404("Report target not found.")

    try:
        return _resolve_target(
            reporter=user,
            target_type=target_type,
            target_id=target_id,
        )
    except ValidationError as exc:
        raise Http404(
            "Report target not found or unavailable."
        ) from exc


@login_required
@require_http_methods(["GET", "POST"])
def submit_report_view(request, target_type, target_id):
    """Display and process a report with secure target verification."""
    try:
        _require_reporter(request.user)
    except ValidationError as exc:
        raise Http404(
            "Reporting is unavailable for this account."
        ) from exc

    target_type = target_type.upper()

    target = _get_report_target(
        request.user,
        target_type,
        target_id,
    )

    if request.method == "POST":
        form = ModerationReportForm(request.POST)

        if form.is_valid():
            try:
                report = submit_report(
                    reporter=request.user,
                    target_type=target_type,
                    target_id=target_id,
                    reason=form.cleaned_data["reason"],
                    description=form.cleaned_data["description"],
                )
            except ValidationError:
                form.add_error(
                    None,
                    "We could not submit this report. "
                    "Please check the details and try again.",
                )
            else:
                messages.success(
                    request,
                    "Your report has been submitted for review.",
                )
                return redirect(
                    reverse(
                        "moderation:report_success",
                        kwargs={"report_id": report.pk},
                    )
                )
    else:
        form = ModerationReportForm()

    return render(
        request,
        "moderation/report_form.html",
        {
            "form": form,
            "target_type": target_type,
            "target_id": target_id,
            "target_label": REPORT_TARGET_LABELS[target_type],
            "target": target,
        },
    )


@login_required
@require_http_methods(["GET"])
def report_success(request, report_id):
    """Only the original reporter may view their confirmation."""
    report = ModerationReport.objects.filter(
        pk=report_id,
        reporter=request.user,
    ).first()

    if report is None:
        raise Http404("Report not found.")

    return render(
        request,
        "moderation/report_success.html",
        {"report": report},
    )


@login_required
@require_http_methods(["GET"])
def moderator_dashboard(request):
    """Read-only, permission-protected report queue."""
    require_review_reports(request.user)

    all_reports = ModerationReport.objects.all()
    status_counts = {
        "all": all_reports.count(),
        "pending": all_reports.filter(
            status=ModerationReport.Status.PENDING
        ).count(),
        "in_review": all_reports.filter(
            status=ModerationReport.Status.IN_REVIEW
        ).count(),
        "resolved": all_reports.filter(
            status=ModerationReport.Status.RESOLVED
        ).count(),
        "dismissed": all_reports.filter(
            status=ModerationReport.Status.DISMISSED
        ).count(),
    }

    status_filter = request.GET.get("status", "").strip().upper()
    valid_statuses = {
        choice.value for choice in ModerationReport.Status
    }

    if status_filter not in valid_statuses:
        status_filter = ""

    origin_filter = request.GET.get("origin", "").strip().upper()

    valid_origins = {
        choice.value for choice in ModerationReport.Origin
    }

    if origin_filter not in valid_origins:
        origin_filter = ""

    search_query = request.GET.get("q", "").strip()[:100]
    reports = all_reports.select_related(
        "reporter",
        "reviewed_by",
    )

    if status_filter:
        reports = reports.filter(status=status_filter)

    if origin_filter:
        reports = reports.filter(origin=origin_filter)

    if search_query:
        filters = (
            Q(description__icontains=search_query)
            | Q(reporter__email__icontains=search_query)
            | Q(reason__icontains=search_query)
            | Q(target_type__icontains=search_query)
        )

        if search_query.casefold() in {
            "system",
            "automated",
            "automated security system",
            "automated security report",
            "malware detection",
        }:
            filters |= Q(origin=ModerationReport.Origin.SYSTEM)

        if search_query.isdecimal():
            numeric_id = int(search_query)

            if 0 < numeric_id <= 9223372036854775807:
                filters |= Q(pk=numeric_id)

        reports = reports.filter(filters)

    reports = reports.order_by("-created_at", "-pk")
    page_obj = Paginator(reports, 20).get_page(
        request.GET.get("page")
    )

    return render(
        request,
        "moderation/moderator_dashboard.html",
        {
            "page_obj": page_obj,
            "status_counts": status_counts,
            "status_filter": status_filter,
            "search_query": search_query,
            "status_choices": ModerationReport.Status.choices,
            "origin_filter": origin_filter,
            "origin_choices": ModerationReport.Origin.choices,
        },
    )


@login_required
@require_http_methods(["GET"])
def moderator_report_detail(request, report_id):
    """Read-only report evidence; never fetch private target history."""
    require_review_reports(request.user)

    report = get_object_or_404(
        ModerationReport.objects.select_related(
            "reporter",
            "reviewed_by",
        ),
        pk=report_id,
    )

    require_review_report(request.user, report)

    evidence = []

    if report.evidence_snapshot:
        try:
            snapshot = json.loads(report.evidence_snapshot)
        except (ValueError, TypeError):
            snapshot = None

        if isinstance(snapshot, dict):
            for key, value in snapshot.items():
                if isinstance(value, (dict, list)):
                    display_value = json.dumps(
                        value,
                        ensure_ascii=False,
                    )
                elif value is None:
                    display_value = "—"
                else:
                    display_value = str(value)

                evidence.append({
                    "label": key.replace("_", " ").capitalize(),
                    "value": display_value,
                })
        else:
            evidence.append({
                "label": "Evidence",
                "value": report.evidence_snapshot,
            })

    can_enforce = can_manage_moderation(request.user)

    return render(
        request,
        "moderation/moderator_report_detail.html",
        {
            "report": report,
            "evidence_fields": evidence,
            "can_enforce_post": can_enforce,
            "can_enforce_comment": can_enforce,
            "can_restrict_account": can_enforce,
            "restriction_types": (
                AccountRestriction.RestrictionType.choices
            ),
        },
    )


@login_required
@require_http_methods(["POST"])
def moderator_report_action(request, report_id, action):
    """POST-only report transitions with authorization under DB lock."""
    require_review_reports(request.user)

    if action not in {"start", "resolve", "dismiss"}:
        raise Http404("Unknown review action.")

    try:
        report = transition_report(
            report_id=report_id,
            moderator=request.user,
            action=action,
            resolution_note=request.POST.get(
                "resolution_note",
                "",
            ),
        )
    except ModerationReport.DoesNotExist as exc:
        raise Http404("Report not found.") from exc
    except ValidationError as exc:
        return HttpResponseBadRequest(
            "; ".join(exc.messages)
        )

    messages.success(
        request,
        "Report status updated successfully.",
    )

    return redirect(
        "moderation:moderator_report_detail",
        report_id=report.pk,
    )


@login_required
@require_http_methods(["POST"])
def moderator_hide_post(request, report_id):
    """POST-only post enforcement with transactional checks."""
    require_manage_moderation(request.user)

    try:
        hide_reported_post(
            report_id=report_id,
            moderator=request.user,
            reason=request.POST.get("reason", ""),
        )
    except ModerationReport.DoesNotExist as exc:
        raise Http404("Report not found.") from exc
    except ValidationError as exc:
        return HttpResponseBadRequest(
            "; ".join(exc.messages)
        )

    messages.success(
        request,
        "Reported community post hidden successfully.",
    )

    return redirect(
        "moderation:moderator_report_detail",
        report_id=report_id,
    )


@login_required
@require_http_methods(["POST"])
def moderator_hide_comment(request, report_id):
    """POST-only comment enforcement with transactional checks."""
    require_manage_moderation(request.user)

    try:
        hide_reported_comment(
            report_id=report_id,
            moderator=request.user,
            reason=request.POST.get("reason", ""),
        )
    except ModerationReport.DoesNotExist as exc:
        raise Http404("Report not found.") from exc
    except ValidationError as exc:
        return HttpResponseBadRequest(
            "; ".join(exc.messages)
        )

    messages.success(
        request,
        "Reported community comment hidden successfully.",
    )

    return redirect(
        "moderation:moderator_report_detail",
        report_id=report_id,
    )


@login_required
@require_http_methods(["POST"])
def moderator_restrict_account(request, report_id):
    """Issue an account restriction through a reviewed user report."""
    require_manage_moderation(request.user)

    restriction_type = request.POST.get(
        "restriction_type",
        "",
    )
    reason = request.POST.get("reason", "")
    expiry_text = request.POST.get("expires_at", "").strip()

    expires_at = None

    if expiry_text:
        expires_at = parse_datetime(expiry_text)

        if expires_at is None:
            return HttpResponseBadRequest(
                "Invalid expiration date and time."
            )

        if timezone.is_naive(expires_at):
            expires_at = timezone.make_aware(
                expires_at,
                timezone.get_current_timezone(),
            )

    try:
        restrict_reported_account(
            report_id=report_id,
            moderator=request.user,
            restriction_type=restriction_type,
            reason=reason,
            expires_at=expires_at,
        )
    except ModerationReport.DoesNotExist as exc:
        raise Http404("Report not found.") from exc
    except ValidationError as exc:
        return HttpResponseBadRequest(
            "; ".join(exc.messages)
        )

    messages.success(
        request,
        "Developer account restriction applied successfully.",
    )

    return redirect(
        "moderation:moderator_report_detail",
        report_id=report_id,
    )
