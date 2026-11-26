from django.urls import path

from . import api_views


urlpatterns = [

    path(
        "api/conversations/<int:conversation_id>/attachments/",
        api_views.upload_attachment,
        name="api_upload_attachment",
    ),

    path(
        "api/conversations/<int:conversation_id>/reply/",
        api_views.reply_message,
        name="api_reply_message",
    ),

    path(
        "api/conversations/<int:conversation_id>/messages/<int:message_id>/edit/",
        api_views.update_message,
        name="api_edit_message",
    ),

    path(
        "api/conversations/<int:conversation_id>/messages/<int:message_id>/delete/",
        api_views.remove_message,
        name="api_delete_message",
    ),

    path(
        "api/attachments/<int:attachment_id>/warning/",
        api_views.attachment_warning,
        name="api_attachment_warning",
    ),

    path(
        "api/attachments/<int:attachment_id>/download/",
        api_views.download_attachment,
        name="api_download_attachment",
    ),

    path(
        "api/attachments/<int:attachment_id>/preview/",
        api_views.preview_attachment,
        name="api_preview_attachment",
    ),
]
