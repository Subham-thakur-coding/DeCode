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


    const list = document.getElementById("message-list");
    const config = document.getElementById("chat-conversation-id");

    if (!list || !config) {
        return;
    }

    const conversationId = JSON.parse(config.textContent);
    const versions = new Map();

    function validId(value) {
        return Number.isSafeInteger(Number(value))
            && Number(value) > 0;
    }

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

    function formatSize(value) {
        const size = Number(value);

        if (!Number.isFinite(size) || size < 1) {
            return "Unknown size";
        }

        return size >= 1000000
            ? (size / 1000000).toFixed(2) + " MB"
            : Math.ceil(size / 1000) + " KB";
    }

    function findRow(id) {
        if (!validId(id)) {
            return null;
        }

        return list.querySelector(
            '[data-message-id="' + Number(id) + '"]'
        );
    }

    function validateMediaUrl(value) {
        const url = new URL(value);

        if (
            url.protocol !== "https:"
            || !/^[a-f0-9]{32}\.r2\.cloudflarestorage\.com$/.test(
                url.hostname
            )
            || url.username
            || url.password
            || url.port
        ) {
            throw new Error("Invalid media destination.");
        }

        return url.href;
    }

    function createAttachment(attachment) {
        if (
            !attachment
            || !validId(attachment.id)
            || attachment.malware_scanned !== false
        ) {
            return null;
        }

        const card = create(
            "div",
            "decode-message-attachment"
        );

        card.dataset.attachmentId = String(attachment.id);

        const details = create(
            "div",
            "decode-message-file-details"
        );

        details.append(
            create(
                "strong",
                "decode-message-filename",
                attachment.filename || "Attachment"
            ),
            create(
                "span",
                "decode-message-filesize",
                formatSize(attachment.size)
            ),
            create(
                "span",
                "decode-message-file-warning",
                "Not malware scanned"
            )
        );

        const actions = create(
            "div",
            "decode-message-file-actions"
        );

        if (
            attachment.is_image === true
            && attachment.content_type === "image/webp"
        ) {
            const preview = create(
                "button",
                "decode-message-file-button",
                "View image"
            );

            preview.type = "button";

            preview.dataset.decodePreviewAttachment =
                String(attachment.id);

            actions.appendChild(preview);
        }

        const download = create(
            "button",
            "decode-message-file-button",
            "Download"
        );

        download.type = "button";

        download.dataset.decodeDownloadAttachment =
            String(attachment.id);

        actions.appendChild(download);

        card.append(details, actions);

        return card;
    }

    function acceptMessage(message) {
        if (
            !message
            || !validId(message.id)
            || Number(message.conversation_id)
                !== Number(conversationId)
            || !Array.isArray(message.attachments)
        ) {
            return false;
        }

        const id = String(message.id);
        const deleted = message.is_deleted === true;

        const timestamp = Date.parse(
            message.deleted_at
            || message.edited_at
            || message.created_at
        );

        if (!Number.isFinite(timestamp)) {
            return false;
        }

        const previous = versions.get(id);

        if (previous) {
            if (previous.deleted && !deleted) {
                return false;
            }

            if (timestamp < previous.timestamp) {
                return false;
            }
        }

        versions.set(id, {
            deleted,
            timestamp
        });

        return true;
    }

    function decorate(row, message) {
        if (!row || !message) {
            return false;
        }

        const bubble = row.firstElementChild;

        if (!bubble) {
            return false;
        }

        const body = bubble.querySelector(
            "p.whitespace-pre-wrap"
        );

        if (!body) {
            return false;
        }

        row.dataset.senderId = String(message.sender_id);

        row.dataset.deleted =
            message.is_deleted === true ? "true" : "false";

        row.dataset.replyToId =
            message.reply_to_id == null
                ? ""
                : String(message.reply_to_id);

        bubble.querySelectorAll(
            ".decode-message-attachments, .decode-edited-label"
        ).forEach(node => node.remove());

        if (message.is_deleted === true) {
            body.hidden = false;

            body.textContent =
                "This message was deleted.";

            body.classList.add("decode-deleted-message");

            return true;
        }

        body.classList.remove("decode-deleted-message");

        body.textContent = message.body || "";
        body.hidden = !message.body;

        if (message.attachments.length) {
            const container = create(
                "div",
                "decode-message-attachments"
            );

            for (const attachment of message.attachments) {
                const card = createAttachment(attachment);

                if (card) {
                    container.appendChild(card);
                }
            }

            if (container.childElementCount) {
                body.after(container);
            }
        }

        if (message.edited_at) {
            bubble.appendChild(
                create(
                    "span",
                    "decode-edited-label",
                    "Edited"
                )
            );
        }

        return true;
    }

    function updateExisting(message) {
        const row = findRow(message.id);

        return row
            ? decorate(row, message)
            : false;
    }

    function visibleMessageIds() {
        return Array.from(
            list.querySelectorAll("[data-message-id]")
        )
            .map(row => Number(row.dataset.messageId))
            .filter(validId);
    }

    listen(list, "click", async event => {
        const button = event.target.closest(
            "[data-decode-preview-attachment]"
        );

        if (!button || button.disabled) {
            return;
        }

        const id = Number(
            button.dataset.decodePreviewAttachment
        );

        if (!validId(id)) {
            return;
        }

        const card = button.closest(
            ".decode-message-attachment"
        );

        if (!card) {
            return;
        }

        const existing = card.querySelector(
            ".decode-attachment-preview"
        );

        if (existing) {
            existing.remove();
            button.textContent = "View image";
            return;
        }

        button.disabled = true;
        button.textContent = "Loading...";

        try {
            const response = await fetch(
                "/messages/api/attachments/" + id + "/preview/",
                {
                    signal: session?.signal,
                    credentials: "same-origin",
                    cache: "no-store",
                    redirect: "error",
                    headers: {
                        "Accept": "application/json"
                    }
                }
            );

            if (!response.ok) {
                throw new Error("Preview unavailable.");
            }

            const result = await response.json();

            const url = validateMediaUrl(
                result.preview_url
            );

            if (!active() || !card.isConnected) {
                return;
            }

            const image = create(
                "img",
                "decode-attachment-preview"
            );

            image.alt = "Shared image attachment";
            image.referrerPolicy = "no-referrer";

            listen(image, "error", () => {
                image.remove();
                button.textContent = "Retry preview";
            }, { once: true });

            image.src = url;

            card.prepend(image);

            button.textContent = "Hide image";

        } catch {
            button.textContent = "Retry preview";

        } finally {
            button.disabled = false;
        }
    });

    const hydration = document.getElementById(
        "decode-chat-message-hydration"
    );

    if (hydration) {
        const messages = JSON.parse(
            hydration.textContent
        );

        if (Array.isArray(messages)) {
            for (const message of messages) {
                if (acceptMessage(message)) {
                    updateExisting(message);
                }
            }
        }
    }

    window.DecodeChatRenderer = Object.freeze({
        acceptMessage,
        decorate,
        updateExisting,
        visibleMessageIds
    });

    const ownedRenderer = window.DecodeChatRenderer;

    session?.cleanup(() => {
        if (window.DecodeChatRenderer === ownedRenderer) {
            delete window.DecodeChatRenderer;
        }
    });
})();
