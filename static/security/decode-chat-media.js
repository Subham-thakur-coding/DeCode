(() => {
    "use strict";

    const session = window.DecodeChatSession?.create();

    const active = () => (
        !session || session.isActive()
    );

    function listen(target, event, callback, options) {
        if (session) {
            session.listen(
                target, event, callback, options
            );
        } else {
            target.addEventListener(
                event, callback, options
            );
        }
    }

    function observe(observer, target, options) {
        if (session) {
            session.observe(
                observer, target, options
            );
        } else {
            observer.observe(target, options);
        }
    }


    const byId = id => document.getElementById(id);

    const form = byId("message-form");
    const input = byId("message-input");
    const select = byId("decode-attachment-select");
    const fileInput = byId("decode-attachment-file");
    const panel = byId("decode-attachment-panel");
    const upload = byId("decode-attachment-upload");
    const remove = byId("decode-attachment-remove");
    const progress = byId("decode-upload-progress");
    const uploadStatus = byId("decode-upload-status");

    if (!form || !input || !select || !panel) {
        return;
    }

    const conversationId = JSON.parse(
        byId("chat-conversation-id").textContent
    );

    const csrfToken = form.querySelector(
        'input[name="csrfmiddlewaretoken"]'
    ).value;

    const base = "/messages/api/";

    const MAX_BYTES = 5000000;

    const allowedExtensions = new Set([
        "jpg", "jpeg", "png", "webp",
        "gif", "pdf", "txt"
    ]);

    let selectedFile = null;
    let attempt = null;
    let uploading = false;

    function formatSize(bytes) {
        return bytes >= 1000000
            ? (bytes / 1000000).toFixed(2) + " MB"
            : Math.max(1, Math.ceil(bytes / 1000)) + " KB";
    }

    function syncControls() {
        if (!active()) {
            return;
        }
        window.DecodeChatActions?.setAttachmentLocked(
            uploading || !!attempt
        );

        window.DecodeChatActions?.setAttachmentSelection(
            selectedFile !== null
        );

        select.disabled = (
            input.disabled
            || uploading
            || !!attempt
            || !window.DecodeChatActions?.canSelectAttachment()
        );
        fileInput.disabled = select.disabled;

        upload.disabled = (
            !selectedFile
            || uploading
            || input.disabled
            || !window.DecodeChatActions?.canUpload()
        );

        remove.disabled = uploading || !!attempt;
    }

    function resetSelection() {
        selectedFile = null;
        attempt = null;
        fileInput.value = "";
        panel.hidden = true;
        progress.hidden = true;
        progress.value = 0;
        uploadStatus.textContent = "";
        upload.textContent = "Send attachment";
        syncControls();
    }

    listen(select, "click", () => {
        if (!select.disabled) {
            fileInput.click();
        }
    });

    listen(fileInput, "change", () => {
        const file = fileInput.files[0];

        if (!file || uploading || attempt) {
            return;
        }

        if (!window.DecodeChatActions?.canSelectAttachment()) {
            fileInput.value = "";
            selectedFile = null;
            syncControls();
            return;
        }

        const extension = file.name
            .split(".")
            .pop()
            .toLowerCase();

        panel.hidden = false;

        if (
            !allowedExtensions.has(extension)
            || file.size < 1
            || file.size > MAX_BYTES
        ) {
            selectedFile = null;
            fileInput.value = "";

            byId("decode-selected-filename").textContent =
                "File not accepted";

            byId("decode-selected-filesize").textContent = "";

            uploadStatus.textContent =
                "Choose a supported image, PDF or text file up to 5 MB.";

            syncControls();
            return;
        }

        selectedFile = file;

        byId("decode-selected-filename").textContent = file.name;

        byId("decode-selected-filesize").textContent =
            formatSize(file.size);

        uploadStatus.textContent =
            "Ready to send. Your message draft will be used as the caption.";

        syncControls();
    });

    listen(remove, "click", () => {
        if (!uploading && !attempt) {
            resetSelection();
        }
    });

    // Prevent accidental text-only submission when a file
    // has been selected or an attachment retry is pending.
    listen(form, "submit", event => {
        if (selectedFile || uploading || attempt) {
            event.preventDefault();
            event.stopImmediatePropagation();

            if (!upload.disabled) {
                upload.click();
            }
        }
    }, true);

    listen(upload, "click", () => {
        if (!window.DecodeChatActions?.canUpload()) {
            uploadStatus.textContent =
                "Finish the current message action before uploading.";
            return;
        }

        if (
            uploading
            || input.disabled
            || !selectedFile
        ) {
            return;
        }

        if (!attempt) {
            if (
                !window.crypto
                || typeof window.crypto.randomUUID !== "function"
            ) {
                uploadStatus.textContent =
                    "Secure browser context required for uploads.";
                return;
            }

            attempt = {
                id: window.crypto.randomUUID(),
                body: input.value.trim(),
                replyId: window.DecodeChatActions.getReplyId()
            };
        }

        if (
            window.DecodeChatActions.getReplyId()
                !== attempt.replyId
        ) {
            uploadStatus.textContent =
                "The original reply target must be preserved.";
            return;
        }

        if (input.value.trim() !== attempt.body) {
            uploadStatus.textContent =
                "Restore the original caption before retrying this upload.";
            return;
        }

        uploading = true;
        input.readOnly = true;
        syncControls();

        progress.hidden = false;
        progress.value = 0;

        uploadStatus.textContent = "Uploading attachment...";

        const data = new FormData();

        data.append("attachment", selectedFile);
        data.append("body", attempt.body);
        data.append("client_message_id", attempt.id);

        if (attempt.replyId !== null) {
            data.append(
                "reply_to_id",
                String(attempt.replyId)
            );
        }

        const xhr = new XMLHttpRequest();

        const abortUpload = () => xhr.abort();

        session?.signal?.addEventListener(
            "abort",
            abortUpload,
            { once: true }
        );

        xhr.addEventListener("loadend", () => {
            session?.signal?.removeEventListener(
                "abort",
                abortUpload
            );
        }, { once: true });

        xhr.open(
            "POST",
            base + "conversations/" + conversationId + "/attachments/"
        );

        xhr.timeout = 120000;

        xhr.setRequestHeader("X-CSRFToken", csrfToken);

        xhr.setRequestHeader("Accept", "application/json");

        listen(xhr.upload, "progress", event => {
            if (event.lengthComputable) {
                progress.value =
                    Math.round(event.loaded / event.total * 100);

                if (progress.value === 100) {
                    uploadStatus.textContent =
                        "Validating and saving attachment...";
                }
            }
        });

        function retry(message) {
            uploading = false;
            uploadStatus.textContent = message;
            upload.textContent = "Retry attachment";
            syncControls();
        }

        listen(xhr, "load", () => {
            if (!active()) {
                return;
            }
            let result;

            try {
                result = JSON.parse(xhr.responseText);
            } catch {
                retry("Upload result uncertain. Retry the same attachment.");
                return;
            }

            if (
                (xhr.status === 200 || xhr.status === 201)
                && result.message
                && result.message.id
                && Number(result.message.conversation_id)
                    === Number(conversationId)
                && String(result.message.client_message_id)
                    === attempt.id
                && (
                    result.message.reply_to_id == null
                        ? null
                        : Number(result.message.reply_to_id)
                ) === attempt.replyId
                && Array.isArray(result.message.attachments)
                && result.message.attachments.length === 1
            ) {
                if (input.value.trim() === attempt.body) {
                    input.value = "";

                    input.dispatchEvent(
                        new Event("input", { bubbles: true })
                    );
                }

                uploading = false;
                input.readOnly = false;
                resetSelection();

                window.DecodeChatActions?.attachmentSaved(
                    result.message
                );

                document.dispatchEvent(
                    new CustomEvent("decode:attachment-saved", {
                        detail: result.message
                    })
                );
                return;
            }

            if ([400, 401, 403, 404, 429].includes(xhr.status)) {
                uploading = false;
                attempt = null;
                input.readOnly = false;

                uploadStatus.textContent =
                    typeof result.error === "string"
                        ? result.error
                        : "Attachment rejected. Check the file or permissions.";

                upload.textContent = "Send attachment";
                syncControls();
                return;
            }

            retry("Upload result uncertain. Retry the same attachment.");
        });

        listen(xhr, "error", () => {
            retry("Network error. Retry the same attachment.");
        });

        listen(xhr, "timeout", () => {
            retry("Upload timed out. Retry the same attachment.");
        });

        listen(xhr, "abort", () => {
            retry("Upload interrupted. Retry the same attachment.");
        });

        xhr.send(data);
    });

    const dialog = byId("decode-download-dialog");
    const confirm = byId("decode-download-confirm");
    const cancel = byId("decode-download-cancel");
    const downloadStatus = byId("decode-download-status");

    let warning = null;
    let warningSequence = 0;
    let downloading = false;

    async function requestJson(url, options = {}) {
        const response = await fetch(url, {
            signal: session?.signal,
            ...options,
            credentials: "same-origin",
            cache: "no-store",
            redirect: "error",
            headers: {
                "Accept": "application/json",
                ...(options.headers || {})
            }
        });

        if (!response.ok) {
            throw new Error("Attachment request failed.");
        }

        return response.json();
    }

    function validAttachmentId(value) {
        return /^[1-9][0-9]{0,18}$/.test(String(value));
    }

    async function openWarning(attachmentId) {
        if (
            !validAttachmentId(attachmentId)
            || dialog.open
            || downloading
        ) {
            return;
        }

        const sequence = ++warningSequence;

        warning = null;
        confirm.disabled = true;

        byId("decode-download-filename").textContent =
            "Loading attachment...";

        byId("decode-download-filesize").textContent = "";

        byId("decode-download-warning").textContent = "";

        downloadStatus.textContent = "";

        dialog.showModal();
        cancel.focus();

        try {
            const result = await requestJson(
                base + "attachments/" + attachmentId + "/warning/"
            );

            if (
                !active()
                || sequence !== warningSequence
                || !dialog.open
            ) {
                return;
            }

            if (
                result.acknowledgment_required !== true
                || result.malware_scanned !== false
                || typeof result.warning_token !== "string"
                || typeof result.warning !== "string"
                || !result.warning.trim()
                || String(result.attachment_id) !== String(attachmentId)
            ) {
                throw new Error("Invalid warning response.");
            }

            warning = {
                id: attachmentId,
                token: result.warning_token
            };

            byId("decode-download-filename").textContent =
                result.filename;

            byId("decode-download-filesize").textContent =
                formatSize(result.size);

            byId("decode-download-warning").textContent =
                result.warning;

            confirm.disabled = false;

        } catch {
            if (sequence === warningSequence && dialog.open) {
                downloadStatus.textContent =
                    "Attachment unavailable or access denied.";
            }
        }
    }

    listen(cancel, "click", () => {
        if (!downloading) {
            dialog.close();
        }
    });

    listen(dialog, "cancel", event => {
        if (downloading) {
            event.preventDefault();
        }
    });

    listen(dialog, "close", () => {
        warningSequence += 1;
        warning = null;
        confirm.disabled = true;
    });

    listen(confirm, "click", async () => {
        if (!warning || downloading || !dialog.open) {
            return;
        }

        const current = warning;

        downloading = true;
        confirm.disabled = true;
        cancel.disabled = true;

        downloadStatus.textContent =
            "Checking attachment permissions...";

        try {
            const result = await requestJson(
                base + "attachments/" + current.id + "/download/",
                {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrfToken
                    },
                    body: JSON.stringify({
                        acknowledged: true,
                        warning_token: current.token
                    })
                }
            );

            if (!active()) {
                return;
            }

            const url = new URL(result.download_url);

            if (
                url.protocol !== "https:"
                || !/^[a-f0-9]{32}\.r2\.cloudflarestorage\.com$/.test(url.hostname)
                || url.port
                || url.username
                || url.password
            ) {
                throw new Error("Invalid download destination.");
            }

            dialog.close();

            // The API returns a short-lived attachment URL.
            // Never persist it in local storage or the message DOM.
            window.location.assign(url.href);

        } catch {
            warning = null;

            downloadStatus.textContent =
                "Download authorization failed. Close this warning and try again.";

        } finally {
            downloading = false;
            cancel.disabled = false;
            confirm.disabled = true;
        }
    });

    listen(document, "click", event => {
        const button = event.target.closest(
            "[data-decode-download-attachment]"
        );

        if (!button) {
            return;
        }

        event.preventDefault();

        openWarning(
            button.dataset.decodeDownloadAttachment
        );
    });

    const observer = new MutationObserver(syncControls);

    observe(observer, input, {
        attributes: true,
        attributeFilter: ["disabled"]
    });

    listen(document,
        "decode:action-state-changed",
        syncControls
    );

    syncControls();

    session?.cleanup(() => {
        warningSequence += 1;
        warning = null;

        if (dialog.open) {
            dialog.close();
        }
    });
})();
