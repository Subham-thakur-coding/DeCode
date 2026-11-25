from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from django.http import Http404

from moderation.models import ModerationAuditLog
from support.models import BugReport, ContactRequest


def require_support_manager(user):
    if not (
        user.is_authenticated
        and user.is_active
        and user.is_staff
        and user.is_superuser
    ):
        raise PermissionDenied


def get_support_model(kind):
    if kind == "bugs":
        return BugReport
    if kind == "contacts":
        return ContactRequest
    raise Http404("Support section not found.")


class SupportManagementForm(forms.Form):
    status = forms.ChoiceField()
    admin_notes = forms.CharField(
        required=False,
        max_length=10000,
        widget=forms.Textarea(attrs={"rows": 6}),
    )

    def __init__(self, *args, model, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = model.Status.choices

        for field in self.fields.values():
            field.widget.attrs["class"] = (
                "w-full rounded-xl border border-white/10 "
                "bg-[#080D19] px-4 py-3 text-sm text-white "
                "outline-none focus:border-cyan-400/60 "
                "decode-dark-select"
            )


@login_required
@never_cache
@require_http_methods(["GET"])
def support_queue(request, kind):
    require_support_manager(request.user)
    model = get_support_model(kind)
    is_bug = model is BugReport

    all_records = model.objects.all()

    counts = {
        row["status"]: row["total"]
        for row in all_records.values("status").annotate(
            total=Count("pk")
        )
    }

    statistics = [
        {
            "label": label,
            "count": counts.get(value, 0),
        }
        for value, label in model.Status.choices
    ]

    status = request.GET.get("status", "").strip()
    category = request.GET.get("category", "").strip()
    query = request.GET.get("q", "").strip()[:100]

    category_choices = (
        model.Severity.choices
        if is_bug
        else model.Category.choices
    )

    if status not in dict(model.Status.choices):
        status = ""

    if category not in dict(category_choices):
        category = ""

    records = all_records.select_related(
        "reporter" if is_bug else "user"
    )

    if status:
        records = records.filter(status=status)

    if category:
        records = records.filter(
            **{
                "severity" if is_bug else "category": category
            }
        )

    if query:
        if is_bug:
            filters = (
                Q(tracking_id__icontains=query)
                | Q(title__icontains=query)
                | Q(description__icontains=query)
                | Q(reporter__email__icontains=query)
            )
        else:
            filters = (
                Q(subject__icontains=query)
                | Q(name__icontains=query)
                | Q(email__icontains=query)
                | Q(message__icontains=query)
            )

        if query.isascii() and query.isdecimal():
            number = int(query)
            if 0 < number <= 9223372036854775807:
                filters |= Q(pk=number)

        records = records.filter(filters)

    page_obj = Paginator(
        records.order_by("-created_at", "-pk"),
        20,
    ).get_page(request.GET.get("page"))

    return render(
        request,
        "moderation/support_queue.html",
        {
            "kind": kind,
            "is_bug": is_bug,
            "heading": (
                "Bug reports" if is_bug else "Contact requests"
            ),
            "statistics": statistics,
            "total": sum(counts.values()),
            "page_obj": page_obj,
            "status_choices": model.Status.choices,
            "category_choices": category_choices,
            "status_filter": status,
            "category_filter": category,
            "search_query": query,
        },
    )


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def support_detail(request, kind, record_id):
    require_support_manager(request.user)
    model = get_support_model(kind)
    is_bug = model is BugReport

    if request.method == "POST":
        form = SupportManagementForm(
            request.POST,
            model=model,
        )

        if form.is_valid():
            with transaction.atomic():
                actor = get_user_model().objects.select_for_update().get(
                    pk=request.user.pk
                )
                require_support_manager(actor)

                record = get_object_or_404(
                    model.objects.select_for_update(),
                    pk=record_id,
                )

                previous_status = record.status
                previous_notes = record.admin_notes

                record.status = form.cleaned_data["status"]
                record.admin_notes = form.cleaned_data["admin_notes"]

                notes_changed = previous_notes != record.admin_notes

                if previous_status != record.status or notes_changed:
                    record.save(
                        update_fields=[
                            "status",
                            "admin_notes",
                            "updated_at",
                        ]
                    )

                    ModerationAuditLog.objects.create(
                        actor=actor,
                        event_type=(
                            "SUPPORT_BUG_UPDATED"
                            if is_bug
                            else "SUPPORT_CONTACT_UPDATED"
                        ),
                        report=None,
                        details={
                            "schema_version": 1,
                            "support_type": kind,
                            "support_id": record.pk,
                            "previous_status": previous_status,
                            "new_status": record.status,
                            "admin_notes_changed": notes_changed,
                        },
                    )

            messages.success(
                request,
                "Support record updated successfully.",
            )

            return redirect(
                "moderation:support_detail",
                kind=kind,
                record_id=record_id,
            )

        record = get_object_or_404(model, pk=record_id)

    else:
        record = get_object_or_404(model, pk=record_id)

        form = SupportManagementForm(
            model=model,
            initial={
                "status": record.status,
                "admin_notes": record.admin_notes,
            },
        )

    return render(
        request,
        "moderation/support_detail.html",
        {
            "record": record,
            "kind": kind,
            "is_bug": is_bug,
            "form": form,
        },
    )
