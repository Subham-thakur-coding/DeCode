
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from profiles.models import DeveloperProfile

from .models import Connection
from .services import (
    accept_connection_request,
    cancel_connection_request,
    reject_connection_request,
    remove_connection,
    send_connection_request,
)


@login_required
def connection_dashboard(request):
    incoming = (
        Connection.objects
        .filter(
            receiver=request.user,
            status=Connection.Status.PENDING,
        )
        .select_related("sender", "sender__developer_profile")
    )

    outgoing = (
        Connection.objects
        .filter(
            sender=request.user,
            status=Connection.Status.PENDING,
        )
        .select_related("receiver", "receiver__developer_profile")
    )

    accepted = (
        Connection.objects
        .filter(
            Q(sender=request.user) | Q(receiver=request.user),
            status=Connection.Status.ACCEPTED,
        )
        .select_related(
            "sender",
            "receiver",
            "sender__developer_profile",
            "receiver__developer_profile",
        )
    )

    connected_developers = []

    for connection in accepted:
        other_user = (
            connection.receiver
            if connection.sender_id == request.user.pk
            else connection.sender
        )

        connected_developers.append({
            "connection": connection,
            "profile": other_user.developer_profile,
        })

    return render(
        request,
        "connections/dashboard.html",
        {
            "incoming": incoming,
            "outgoing": outgoing,
            "connected_developers": connected_developers,
        },
    )


@login_required
@require_POST
def send_request_view(request, username):
    profile = get_object_or_404(
        DeveloperProfile.objects.select_related("user"),
        username=username,
        user__is_active=True,
    )

    try:
        send_connection_request(
            sender=request.user,
            receiver=profile.user,
        )
    except ValidationError as error:
        messages.error(request, "; ".join(error.messages))
    else:
        messages.success(
            request,
            "Connection request sent successfully.",
        )

    return redirect(
        "profiles:detail",
        username=profile.username,
    )


@login_required
@require_POST
def accept_request_view(request, pk):
    connection = get_object_or_404(Connection, pk=pk)

    try:
        accept_connection_request(connection, request.user)
    except (ValidationError, Connection.DoesNotExist) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Connection request accepted.")

    return redirect("connections:dashboard")


@login_required
@require_POST
def reject_request_view(request, pk):
    connection = get_object_or_404(Connection, pk=pk)

    try:
        reject_connection_request(connection, request.user)
    except (ValidationError, Connection.DoesNotExist) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Connection request rejected.")

    return redirect("connections:dashboard")


@login_required
@require_POST
def cancel_request_view(request, pk):
    connection = get_object_or_404(Connection, pk=pk)

    try:
        cancel_connection_request(connection, request.user)
    except (ValidationError, Connection.DoesNotExist) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Connection request cancelled.")

    return redirect("connections:dashboard")


@login_required
@require_POST
def remove_connection_view(request, pk):
    connection = get_object_or_404(Connection, pk=pk)

    try:
        remove_connection(connection, request.user)
    except (ValidationError, Connection.DoesNotExist) as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Connection removed successfully.")

    return redirect("connections:dashboard")
