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
    const list = byId("message-list");
    const form = byId("message-form");
    const input = byId("message-input");
    const sendButton = byId("send-button");
    const attachmentPanel = byId("decode-attachment-panel");

    if (!list || !form || !input || !sendButton) {
        return;
    }

    const conversationId = Number(JSON.parse(
        byId("chat-conversation-id").textContent
    ));

    const currentUserId = Number(JSON.parse(
        byId("chat-current-user-id").textContent
    ));

    const csrfToken = form.querySelector(
        'input[name="csrfmiddlewaretoken"]'
    ).value;

    const base = "/messages/api/conversations/"
        + conversationId + "/";

    let replyId = null;
    let pendingReply = null;
    let busy = false;
    let attachmentLocked = false;
    let selectedMessageId = null;
    let attachmentSelection = false;

    function create(tag, className, text) {
        const node = document.createElement(tag);

        if (className) {
            node.className = className;
        }

        if (text !== undefined) {
            node.textContent = String(text);
        }

        return node;
    }

    function button(text, className) {
        const node = create(
            "button",
            className || "decode-action-button",
            text
        );

        node.type = "button";

        return node;
    }

    function validId(value) {
        return Number.isSafeInteger(Number(value))
            && Number(value) > 0;
    }

    function getRow(id) {
        if (!validId(id)) {
            return null;
        }

        return list.querySelector(
            '[data-message-id="' + Number(id) + '"]'
        );
    }

    function getMessage(id) {
        const row = getRow(id);

        if (!row) {
            return null;
        }

        const body = row.querySelector(
            "p.whitespace-pre-wrap"
        );

        return {
            id: Number(id),
            senderId: Number(row.dataset.senderId),
            deleted: row.dataset.deleted === "true",
            body: body ? body.textContent : "",
            hasAttachment: !!row.querySelector(
                ".decode-message-attachment"
            )
        };
    }

    function describe(message) {
        if (!message) {
            return "Original message unavailable";
        }

        if (message.deleted) {
            return "This message was deleted.";
        }

        return message.body
            || (message.hasAttachment ? "Attachment" : "Message");
    }

    function author(message) {
        return message
            && message.senderId === currentUserId
            ? "You"
            : "Developer";
    }

    const status = create(
        "p",
        "decode-action-status"
    );

    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");

    form.after(status);

    function notify(text) {
        status.textContent = text;
    }

    const replyPanel = create(
        "div",
        "decode-reply-panel"
    );

    replyPanel.hidden = true;

    const replyDetails = create(
        "div",
        "decode-reply-details"
    );

    const replyTitle = create(
        "strong",
        "decode-reply-title"
    );

    const replyText = create(
        "span",
        "decode-reply-text"
    );

    const cancelReply = button(
        "Cancel",
        "decode-action-button"
    );

    replyDetails.append(replyTitle, replyText);
    replyPanel.append(replyDetails, cancelReply);

    form.before(replyPanel);

    function syncReplyPanel() {
        replyPanel.hidden = replyId === null;

        cancelReply.disabled = (
            busy || !!pendingReply || attachmentLocked
        );

        if (replyId !== null) {
            const message = getMessage(replyId);

            const title = "Replying to " + author(message);
            const description = describe(message);

            if (replyTitle.textContent !== title) {
                replyTitle.textContent = title;
            }

            if (replyText.textContent !== description) {
                replyText.textContent = description;
            }
        }
    }

    function clearReply() {
        replyId = null;
        pendingReply = null;
        syncReplyPanel();
    }

    listen(cancelReply, "click", () => {
        if (!busy && !pendingReply && !attachmentLocked) {
            clearReply();
            notify("");
        }
    });

    function startReply(message) {
        if (
            busy
            || pendingReply
            || attachmentLocked
            || input.disabled
            || message.deleted
        ) {
            notify("Finish the current message before starting a reply.");
            return;
        }

        replyId = message.id;
        syncReplyPanel();
        notify("");
        input.focus();
    }

    // Native dialog provides keyboard focus containment.
    const dialog = create(
        "dialog",
        "decode-message-action-dialog"
    );

    const dialogTitle = create("h2", "", "");
    dialogTitle.id = "decode-message-action-title";

    dialog.setAttribute(
        "aria-labelledby",
        dialogTitle.id
    );

    const dialogDescription = create(
        "p",
        "decode-dialog-description"
    );

    const editLabel = create(
        "label",
        "",
        "Message text"
    );

    editLabel.htmlFor = "decode-edit-message";

    const editInput = create(
        "textarea",
        "decode-edit-input"
    );

    editInput.id = "decode-edit-message";
    editInput.maxLength = 5000;
    editInput.rows = 5;

    const dialogStatus = create(
        "p",
        "decode-action-status"
    );

    dialogStatus.setAttribute("role", "status");

    const dialogButtons = create(
        "div",
        "decode-dialog-buttons"
    );

    const cancelDialog = button("Cancel");
    const confirmDialog = button("Save");

    dialogButtons.append(cancelDialog, confirmDialog);

    dialog.append(
        dialogTitle,
        dialogDescription,
        editLabel,
        editInput,
        dialogStatus,
        dialogButtons
    );

    document.body.appendChild(dialog);

    let dialogMode = null;

    function openDialog(mode, message) {
        if (
            busy
            || input.disabled
            || pendingReply
            || attachmentLocked
            || attachmentSelection
            || message.deleted
            || message.senderId !== currentUserId
        ) {
            return;
        }

        selectedMessageId = message.id;
        dialogMode = mode;

        const editing = mode === "edit";

        dialogTitle.textContent = editing
            ? "Edit message"
            : "Delete for everyone?";

        dialogDescription.textContent = editing
            ? "Update the message text. Existing attachments will remain unchanged."
            : "This message will be removed for everyone in the conversation. This action cannot be undone.";

        editLabel.hidden = !editing;
        editInput.hidden = !editing;

        editInput.value = editing
            ? message.body
            : "";

        confirmDialog.textContent = editing
            ? "Save changes"
            : "Delete for everyone";

        confirmDialog.classList.toggle(
            "decode-action-danger",
            !editing
        );

        dialogStatus.textContent = "";
        confirmDialog.disabled = false;
        cancelDialog.disabled = false;

        dialog.showModal();

        if (editing) {
            editInput.focus();
        } else {
            cancelDialog.focus();
        }
    }

    listen(cancelDialog, "click", () => {
        if (!busy) {
            dialog.close();
        }
    });

    listen(dialog, "cancel", event => {
        if (busy) {
            event.preventDefault();
        }
    });

    listen(dialog, "close", () => {
        selectedMessageId = null;
        dialogMode = null;
        editInput.value = "";
        dialogStatus.textContent = "";
    });

    async function post(path, payload) {
        const controller = new AbortController();

        const abortRequest = () => controller.abort();

        session?.signal?.addEventListener(
            "abort",
            abortRequest,
            { once: true }
        );

        if (!active()) {
            controller.abort();
        }

        const timeout = setTimeout(
            () => controller.abort(),
            30000
        );

        try {
            const response = await fetch(base + path, {
                method: "POST",
                credentials: "same-origin",
                cache: "no-store",
                redirect: "error",
                signal: controller.signal,
                headers: {
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken
                },
                body: JSON.stringify(payload)
            });

            let result;

            try {
                result = await response.json();
            } catch {
                throw new Error(
                    "Request result uncertain. Check the conversation before retrying."
                );
            }

            if (!response.ok) {
                const error = new Error(
                    typeof result.error === "string"
                        ? result.error
                        : "Message action could not be completed."
                );

                error.status = response.status;
                throw error;
            }

            if (
                !result.message
                || !validId(result.message.id)
                || Number(result.message.conversation_id)
                    !== conversationId
                || !Array.isArray(result.message.attachments)
            ) {
                throw new Error(
                    "Unexpected response. Check the conversation before retrying."
                );
            }

            return result.message;

        } finally {
            clearTimeout(timeout);

            session?.signal?.removeEventListener(
                "abort",
                abortRequest
            );
        }
    }

    function deliver(message) {
        if (!active()) {
            return;
        }
        // Reuse the existing HTTP-to-WebSocket renderer bridge.
        document.dispatchEvent(
            new CustomEvent("decode:attachment-saved", {
                detail: message
            })
        );
    }

    listen(confirmDialog, "click", async () => {
        if (busy || !selectedMessageId || !dialogMode) {
            return;
        }

        const id = selectedMessageId;
        const mode = dialogMode;
        const message = getMessage(id);

        if (
            !message
            || message.deleted
            || message.senderId !== currentUserId
            || input.disabled
        ) {
            dialogStatus.textContent =
                "This message is no longer available.";
            return;
        }

        const body = editInput.value.trim();

        if (mode === "edit" && !body) {
            dialogStatus.textContent =
                "Enter a message before saving.";
            return;
        }

        busy = true;

        confirmDialog.disabled = true;
        cancelDialog.disabled = true;
        editInput.disabled = true;

        dialogStatus.textContent = "Saving...";

        try {
            const updated = await post(
                "messages/" + id + "/"
                    + (mode === "edit" ? "edit/" : "delete/"),
                mode === "edit" ? { body } : {}
            );

            if (!active()) {
                return;
            }

            if (Number(updated.id) !== id) {
                throw new Error("Unexpected message response.");
            }

            deliver(updated);

            dialog.close();

            notify(
                mode === "edit"
                    ? "Message updated."
                    : "Message deleted for everyone."
            );

        } catch (error) {
            dialogStatus.textContent =
                error.message || "Message action failed.";

        } finally {
            busy = false;

            confirmDialog.disabled = false;
            cancelDialog.disabled = false;
            editInput.disabled = false;

            syncReplyPanel();
        }
    });

    // Attachment submission is handled by the existing media
    // controller. Text-only replies use the dedicated reply API.
    listen(form, "submit", async event => {
        if (attachmentLocked && !busy) {
            event.preventDefault();
            event.stopImmediatePropagation();

            const upload = byId("decode-attachment-upload");

            if (upload && !upload.disabled) {
                upload.click();
            }

            return;
        }

        if (replyId === null && !busy) {
            return;
        }

        if (busy) {
            event.preventDefault();
            event.stopImmediatePropagation();
            return;
        }

        if (attachmentSelection) {
            return;
        }

        event.preventDefault();
        event.stopImmediatePropagation();

        if (input.disabled) {
            notify("Chat is disconnected. Your reply has been preserved.");
            return;
        }

        const body = input.value.trim();

        if (!body) {
            notify("Enter a reply before sending.");
            return;
        }

        if (!pendingReply) {
            const target = getMessage(replyId);

            if (!target || target.deleted) {
                clearReply();
                notify("The original message is no longer available.");
                return;
            }

            if (!window.crypto?.randomUUID) {
                notify("A secure browser context is required.");
                return;
            }

            pendingReply = {
                id: window.crypto.randomUUID(),
                replyId,
                body
            };
        }

        if (
            pendingReply.body !== body
            || pendingReply.replyId !== replyId
        ) {
            notify("Restore the original reply before retrying.");
            return;
        }

        busy = true;
        syncReplyPanel();

        const originalReadOnly = false;
        input.readOnly = true;

        document.dispatchEvent(
            new Event("decode:action-state-changed")
        );

        notify("Sending reply...");

        try {
            const saved = await post("reply/", {
                reply_to_id: pendingReply.replyId,
                body: pendingReply.body,
                client_message_id: pendingReply.id
            });

            if (
                String(saved.client_message_id)
                    !== pendingReply.id
                || Number(saved.sender_id) !== currentUserId
                || Number(saved.reply_to_id)
                    !== pendingReply.replyId
            ) {
                throw new Error(
                    "Unexpected reply response. Retry the same reply."
                );
            }

            if (!active()) {
                return;
            }

            deliver(saved);

            if (input.value.trim() === pendingReply.body) {
                input.value = "";

                input.dispatchEvent(
                    new Event("input", { bubbles: true })
                );
            }

            clearReply();
            notify("Reply saved successfully.");

        } catch (error) {
            if ([400, 401, 403, 404, 429].includes(error.status)) {
                pendingReply = null;
            }

            notify(
                error.message
                    || "Reply result uncertain. Retry the same reply."
            );

        } finally {
            busy = false;
            input.readOnly =
                originalReadOnly || pendingReply !== null;

            syncReplyPanel();

            document.dispatchEvent(
                new Event("decode:action-state-changed")
            );
        }
    }, true);

    function renderActions(row) {
        const id = Number(row.dataset.messageId);

        if (!validId(id)) {
            return;
        }

        const message = getMessage(id);
        const bubble = row.firstElementChild;

        if (!message || !bubble) {
            return;
        }

        const previous = bubble.querySelector(
            ".decode-message-action-bar"
        );

        if (message.deleted) {
            previous?.remove();
            return;
        }

        const signature = [
            message.senderId,
            Boolean(message.body),
            message.deleted
        ].join(":");

        if (
            previous
            && previous.dataset.actionSignature === signature
        ) {
            return;
        }

        previous?.remove();

        const bar = create(
            "div",
            "decode-message-action-bar"
        );

        bar.dataset.actionSignature = signature;

        const actions = [
            ["reply", "Reply"]
        ];

        if (message.body) {
            actions.push(["copy", "Copy"]);
        }

        if (message.senderId === currentUserId) {
            actions.push(
                ["edit", "Edit"],
                ["delete", "Delete"]
            );
        }

        for (const [action, label] of actions) {
            const control = button(label);

            control.dataset.decodeMessageAction = action;

            if (action === "delete") {
                control.classList.add("decode-action-danger");

                control.setAttribute(
                    "aria-label",
                    "Delete message for everyone"
                );
            }

            bar.appendChild(control);
        }

        bubble.appendChild(bar);
    }

    function renderQuote(row) {
        const bubble = row.firstElementChild;

        if (!bubble) {
            return;
        }

        const previous = bubble.querySelector(
            ".decode-message-quote"
        );

        const targetId = Number(row.dataset.replyToId);

        if (
            row.dataset.deleted === "true"
            || !validId(targetId)
        ) {
            previous?.remove();
            return;
        }

        const target = getMessage(targetId);

        const text = author(target)
            + ": " + describe(target);

        if (previous) {
            if (previous.textContent !== text) {
                previous.textContent = text;
            }
            return;
        }

        const quote = button(
            text,
            "decode-message-quote"
        );

        quote.dataset.decodeQuoteTarget =
            String(targetId);

        const body = bubble.querySelector(
            "p.whitespace-pre-wrap"
        );

        if (body) {
            body.before(quote);
        }
    }

    function refreshRows() {
        for (const row of list.querySelectorAll(
            "[data-message-id]"
        )) {
            renderActions(row);
            renderQuote(row);
        }

        syncReplyPanel();
    }

    listen(list, "click", async event => {
        const quote = event.target.closest(
            "[data-decode-quote-target]"
        );

        if (quote) {
            const target = getRow(
                quote.dataset.decodeQuoteTarget
            );

            if (target) {
                target.scrollIntoView({
                    block: "center",
                    behavior: "smooth"
                });
            } else {
                notify("The original message is not in the loaded history.");
            }

            return;
        }

        const control = event.target.closest(
            "[data-decode-message-action]"
        );

        if (!control) {
            return;
        }

        const row = control.closest("[data-message-id]");
        const message = row && getMessage(
            row.dataset.messageId
        );

        if (!message || message.deleted) {
            return;
        }

        const action = control.dataset.decodeMessageAction;

        if (action === "reply") {
            startReply(message);

        } else if (action === "copy") {
            try {
                await navigator.clipboard.writeText(
                    message.body
                );

                notify("Message copied.");

            } catch {
                notify("Clipboard unavailable. Select and copy the message text.");
            }

        } else if (action === "edit" || action === "delete") {
            openDialog(action, message);
        }
    });

    let refreshQueued = false;

    const observer = new MutationObserver(() => {
        if (refreshQueued) {
            return;
        }

        refreshQueued = true;

        requestAnimationFrame(() => {
            if (!active()) {
                return;
            }
            refreshQueued = false;
            refreshRows();
        });
    });

    observe(observer, list, {
        childList: true,
        subtree: true,
        characterData: true,
        attributes: true,
        attributeFilter: [
            "data-sender-id",
            "data-deleted",
            "data-reply-to-id"
        ]
    });

    window.DecodeChatActions = Object.freeze({
        getReplyId() {
            return replyId;
        },

        canUpload() {
            return !busy && !pendingReply && !dialog.open;
        },

        canSelectAttachment() {
            return !busy
                && !pendingReply
                && !dialog.open
                && !attachmentLocked;
        },

        setAttachmentSelection(value) {
            attachmentSelection = value === true;
        },

        setAttachmentLocked(value) {
            attachmentLocked = value === true;
            syncReplyPanel();
        },

        attachmentSaved(message) {
            if (
                replyId !== null
                && Number(message.reply_to_id) === replyId
            ) {
                clearReply();
            }
        }
    });

    refreshRows();

    const ownedActions = window.DecodeChatActions;

    session?.cleanup(() => {
        if (window.DecodeChatActions === ownedActions) {
            delete window.DecodeChatActions;
        }

        if (dialog.open) {
            dialog.close();
        }
    });
})();
