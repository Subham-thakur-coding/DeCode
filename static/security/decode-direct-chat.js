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


    const conversationId = JSON.parse(
        document.getElementById("chat-conversation-id").textContent
    );

    const currentUserId = JSON.parse(
        document.getElementById("chat-current-user-id").textContent
    );

    const form = document.getElementById("message-form");
    const input = document.getElementById("message-input");
    const sendButton = document.getElementById("send-button");
    const messageList = document.getElementById("message-list");
    const status = document.getElementById("connection-status");
    const errorBox = document.getElementById("chat-error");
    const deliveryStatus = document.getElementById("delivery-status");

    // Django resolves the route; JavaScript substitutes only the message ID.
    const reportMessageUrlTemplate = document.getElementById("decode-reportMessageUrlTemplate-config")?.dataset.reportUrl || "";

    const renderedMessageIds = new Set(
        Array.from(
            messageList.querySelectorAll("[data-message-id]")
        ).map((element) => String(element.dataset.messageId))
    );

    const protocol = window.location.protocol === "https:"
        ? "wss:"
        : "ws:";

    const socketUrl = (
        `${protocol}//${window.location.host}/ws/chat/direct/${conversationId}/`
    );

    const MAX_RECONNECT_DELAY = 30000;
    const ACK_TIMEOUT_MS = 10000;
    const SYNC_TIMEOUT_MS = 15000;

    let socket = null;
    let reconnectTimer = null;
    let ackTimer = null;
    let syncTimer = null;
    let reconnectAttempts = 0;
    let closedByUser = false;
    let connected = false;

    let pendingMessage = null;

    // This cursor advances only after synchronization
    // responses, not when live messages arrive.
    //
    // That prevents a live message from moving the cursor
    // beyond older messages that are still missing.
    let syncCursor = 0;
    let syncInProgress = false;
    let syncRequestedCursor = null;

    // Messages may arrive live while a synchronization
    // request is running. Their IDs are deduplicated
    // against the database history.
    const liveMessageIds = new Set();

    function setConnected(value) {
        connected = value;

        input.disabled = !connected || pendingMessage !== null;

        sendButton.disabled = (
            !connected
            || (pendingMessage !== null && pendingMessage.sent)
        );

        sendButton.textContent = pendingMessage
            ? "Retry"
            : "Send";

        status.textContent = connected
            ? "Connected - Real-time messaging"
            : "Disconnected";

        status.classList.toggle("text-emerald-400", connected);
        status.classList.toggle("text-amber-300", !connected);
    }

    function showError(message) {
        errorBox.textContent = message;
        errorBox.classList.remove("hidden");
    }

    function clearError() {
        errorBox.textContent = "";
        errorBox.classList.add("hidden");
    }

    function setDeliveryStatus(message) {
        deliveryStatus.textContent = message;
    }

    function scrollToBottom() {
        messageList.scrollTop = messageList.scrollHeight;
    }

    function insertMessage(message) {
        if (!window.DecodeChatRenderer.acceptMessage(message)) {
            return;
        }

        if (window.DecodeChatRenderer.updateExisting(message)) {
            return;
        }

        if (!message || message.id == null) {
            return;
        }

        const messageId = String(message.id);

        if (renderedMessageIds.has(messageId)) {
            return;
        }

        const numericId = Number(message.id);

        if (!Number.isSafeInteger(numericId) || numericId < 1) {
            return;
        }

        renderedMessageIds.add(messageId);

        document.getElementById("empty-chat")?.remove();

        const ownMessage = (
            Number(message.sender_id) === Number(currentUserId)
        );

        const wrapper = document.createElement("div");
        wrapper.className = `flex ${ownMessage ? "justify-end" : "justify-start"}`;
        wrapper.dataset.messageId = messageId;

        const bubble = document.createElement("div");

        bubble.className = ownMessage
            ? "max-w-[85%] sm:max-w-[75%] rounded-2xl rounded-br-sm bg-indigo-500 px-4 py-3 text-white"
            : "max-w-[85%] sm:max-w-[75%] rounded-2xl rounded-bl-sm border border-white/10 bg-[#172238] px-4 py-3 text-slate-100";

        const body = document.createElement("p");
        body.className = "whitespace-pre-wrap break-words text-sm leading-6";
        body.textContent = message.body;

        const timestamp = document.createElement("p");

        timestamp.className = ownMessage
            ? "mt-1 text-right text-[10px] text-indigo-100"
            : "mt-1 text-right text-[10px] text-slate-500";

        const date = new Date(message.created_at);

        timestamp.textContent = Number.isNaN(date.getTime())
            ? ""
            : date.toLocaleTimeString([], {
                hour: "2-digit",
                minute: "2-digit",
            });

        const messageActions = document.createElement("div");
        messageActions.className = "mt-2 flex flex-wrap items-center justify-end gap-x-3 gap-y-1";

        const reportLink = document.createElement("a");
        reportLink.href = reportMessageUrlTemplate.replace(
            "123456789/",
            `${encodeURIComponent(messageId)}/`
        );
        reportLink.className = ownMessage
            ? "text-[10px] font-medium text-indigo-100/80 underline-offset-2 transition hover:text-white hover:underline"
            : "text-[10px] font-medium text-slate-400 underline-offset-2 transition hover:text-rose-300 hover:underline";
        reportLink.textContent = "Report message";
        reportLink.setAttribute(
            "aria-label",
            "Report this message to DeCode moderators"
        );

        timestamp.classList.remove("mt-1", "text-right");
        messageActions.append(reportLink, timestamp);
        bubble.append(body, messageActions);
        wrapper.appendChild(bubble);

        window.DecodeChatRenderer.decorate(wrapper, message);

        // Insert messages in ascending database ID order.
        // This also handles a late sync result arriving
        // after a newer live message.
        const existingNodes = messageList.querySelectorAll(
            "[data-message-id]"
        );

        let inserted = false;

        for (const node of existingNodes) {
            const existingId = Number(node.dataset.messageId);

            if (existingId > numericId) {
                messageList.insertBefore(wrapper, node);
                inserted = true;
                break;
            }
        }

        if (!inserted) {
            messageList.appendChild(wrapper);
        }

        scrollToBottom();
    }

    function generateMessageId() {
        if (
            !window.crypto
            || typeof window.crypto.randomUUID !== "function"
        ) {
            throw new Error(
                "Secure message IDs are unavailable. Use localhost or HTTPS."
            );
        }

        return window.crypto.randomUUID();
    }

    function clearAckTimer() {
        if (ackTimer !== null) {
            window.clearTimeout(ackTimer);
            ackTimer = null;
        }
    }

    function clearSyncTimer() {
        if (syncTimer !== null) {
            window.clearTimeout(syncTimer);
            syncTimer = null;
        }
    }

    function sendPendingMessage() {
        if (!pendingMessage) {
            return;
        }

        if (
            !connected
            || !socket
            || socket.readyState !== WebSocket.OPEN
        ) {
            showError(
                "Chat is disconnected. Your draft has been preserved."
            );
            return;
        }

        clearAckTimer();

        try {
            socket.send(JSON.stringify({
                type: "message.send",
                body: pendingMessage.body,
                client_message_id: pendingMessage.id,
            }));

            pendingMessage.sent = true;
            sendButton.disabled = true;

            setDeliveryStatus(
                "Sending message... Waiting for server confirmation."
            );

            clearError();

            const attemptedId = pendingMessage.id;

            ackTimer = window.setTimeout(() => {
                if (
                    !pendingMessage
                    || pendingMessage.id !== attemptedId
                ) {
                    return;
                }

                pendingMessage.sent = false;
                setConnected(connected);

                showError(
                    "Server confirmation is taking longer than expected. You can safely retry."
                );

                setDeliveryStatus(
                    "Message not confirmed. Retry uses the same message ID."
                );
            }, ACK_TIMEOUT_MS);

        } catch {
            pendingMessage.sent = false;
            setConnected(connected);

            showError(
                "Could not send the message. Your draft is preserved."
            );

            setDeliveryStatus(
                "Message not confirmed. Retry when connected."
            );
        }
    }

    function handleAcknowledgement(payload) {
        if (!payload.message || !payload.client_message_id) {
            return;
        }

        insertMessage(payload.message);

        if (
            !pendingMessage
            || String(payload.client_message_id) !== pendingMessage.id
        ) {
            return;
        }

        clearAckTimer();

        if (input.value.trim() === pendingMessage.body) {
            input.value = "";
        }

        pendingMessage = null;
        setConnected(connected);
        clearError();

        setDeliveryStatus("Message saved successfully.");

        input.focus();
    }

    function resolvePendingFromMessage(message) {
        if (
            !pendingMessage
            || !message
            || String(message.client_message_id) !== pendingMessage.id
            || Number(message.sender_id) !== Number(currentUserId)
        ) {
            return;
        }

        handleAcknowledgement({
            client_message_id: pendingMessage.id,
            message,
        });
    }

    function requestMessageSync() {
        if (
            !connected
            || !socket
            || socket.readyState !== WebSocket.OPEN
            || syncInProgress
        ) {
            return;
        }

        syncInProgress = true;
        syncRequestedCursor = syncCursor;

        try {
            socket.send(JSON.stringify({
                type: "message.sync",
                after_id: syncCursor,
            }));

            clearSyncTimer();

            const requestedCursor = syncRequestedCursor;

            syncTimer = window.setTimeout(() => {
                if (
                    !syncInProgress
                    || syncRequestedCursor !== requestedCursor
                ) {
                    return;
                }

                syncInProgress = false;
                syncRequestedCursor = null;

                showError(
                    "Message synchronization timed out. Reconnecting to recover missed messages."
                );

                // Reconnect so the next ready event retries
                // synchronization from the same safe cursor.
                if (socket && socket.readyState === WebSocket.OPEN) {
                    socket.close();
                }
            }, SYNC_TIMEOUT_MS);

        } catch {
            syncInProgress = false;
            syncRequestedCursor = null;

            showError(
                "Could not synchronize messages. Reconnecting..."
            );

            if (socket && socket.readyState === WebSocket.OPEN) {
                socket.close();
            }
        }
    }

    function handleSyncResult(payload) {
        if (!syncInProgress) {
            return;
        }

        clearSyncTimer();

        if (
            !Array.isArray(payload.messages)
            || typeof payload.has_more !== "boolean"
            || !Number.isSafeInteger(payload.next_after_id)
            || payload.next_after_id < syncCursor
        ) {
            syncInProgress = false;
            syncRequestedCursor = null;

            showError(
                "Received an invalid synchronization response."
            );

            if (socket && socket.readyState === WebSocket.OPEN) {
                socket.close();
            }

            return;
        }

        for (const message of payload.messages) {
            insertMessage(message);
            resolvePendingFromMessage(message);
        }

        const previousCursor = syncCursor;
        syncCursor = payload.next_after_id;

        syncInProgress = false;
        syncRequestedCursor = null;

        if (payload.has_more) {
            if (syncCursor <= previousCursor) {
                showError(
                    "Synchronization did not advance. Reconnecting..."
                );

                if (socket && socket.readyState === WebSocket.OPEN) {
                    socket.close();
                }

                return;
            }

            requestMessageSync();
            return;
        }

        liveMessageIds.clear();

        if (!pendingMessage) {
            setDeliveryStatus(
                "Messages synchronized. Enter to send Â· Shift + Enter for a new line"
            );
        }
    }

    function connect() {
        if (closedByUser) {
            return;
        }

        if (closedByUser) {
            return;
        }

        status.textContent = reconnectAttempts > 0
            ? "Reconnecting..."
            : "Connecting...";

        const currentSocket = new WebSocket(socketUrl);
        socket = currentSocket;

        listen(currentSocket, "message", (event) => {
            if (!active() || closedByUser) {
                return;
            }
            if (currentSocket !== socket) {
                return;
            }

            let payload;

            try {
                payload = JSON.parse(event.data);
            } catch {
                showError(
                    "Received an invalid server response."
                );
                return;
            }

            if (payload.type === "connection.ready") {
                reconnectAttempts = 0;
                setConnected(true);
                clearError();

                // Start recovery on every connection,
                // including the initial connection.
                requestMessageSync();

                const visibleIds =
                    window.DecodeChatRenderer.visibleMessageIds();

                try {
                    for (
                        let index = 0;
                        index < visibleIds.length;
                        index += 100
                    ) {
                        currentSocket.send(JSON.stringify({
                            type: "message.refresh",
                            message_ids: visibleIds.slice(
                                index,
                                index + 100
                            )
                        }));
                    }
                } catch {
                    showError(
                        "Could not refresh message history. Reconnecting..."
                    );

                    currentSocket.close();
                    return;
                }


                if (pendingMessage) {
                    pendingMessage.sent = false;
                    sendPendingMessage();
                } else {
                    input.focus();
                }

            } else if (payload.type === "message.sync.result") {
                handleSyncResult(payload);

            } else if (payload.type === "message.ack") {
                handleAcknowledgement(payload);

            } else if (payload.type === "message.changed") {
                insertMessage(payload.message);

            } else if (payload.type === "message.refresh.result") {
                if (Array.isArray(payload.messages)) {
                    for (const message of payload.messages) {
                        insertMessage(message);
                    }
                }

            } else if (payload.type === "message.new") {
                if (payload.message && payload.message.id != null) {
                    liveMessageIds.add(
                        String(payload.message.id)
                    );
                }

                insertMessage(payload.message);
                resolvePendingFromMessage(payload.message);

            } else if (payload.type === "error") {
                showError(
                    payload.message || "Chat operation failed."
                );

                if (pendingMessage) {
                    clearAckTimer();
                    pendingMessage.sent = false;
                    setConnected(connected);

                    setDeliveryStatus(
                        "Message not confirmed. Review the error before retrying."
                    );
                }
            }
        });

        listen(currentSocket, "error", () => {
            if (currentSocket === socket) {
                setConnected(false);
            }
        });

        listen(currentSocket, "close", (event) => {
            if (currentSocket !== socket) {
                return;
            }

            clearAckTimer();
            clearSyncTimer();

            syncInProgress = false;
            syncRequestedCursor = null;

            setConnected(false);

            if (closedByUser) {
                return;
            }

            if (event.code === 4401 || event.code === 4403) {
                showError(
                    "You are not authorized to access this conversation."
                );

                setDeliveryStatus(
                    "Access denied. Any unconfirmed draft remains in the composer."
                );
                return;
            }

            if (pendingMessage) {
                pendingMessage.sent = false;

                setDeliveryStatus(
                    "Connection lost. Your message will be retried after reconnecting."
                );
            }

            reconnectAttempts += 1;

            const delay = Math.min(
                1000 * (2 ** Math.min(reconnectAttempts - 1, 5)),
                MAX_RECONNECT_DELAY
            );

            status.textContent = "Reconnecting...";

            reconnectTimer = window.setTimeout(
                connect,
                delay
            );
        });
    }

    listen(document, "decode:attachment-saved", event => {
        insertMessage(event.detail);
    });

    listen(form, "submit", (event) => {
        event.preventDefault();

        if (pendingMessage) {
            if (!pendingMessage.sent) {
                sendPendingMessage();
            }
            return;
        }

        const body = input.value.trim();

        if (!body) {
            return;
        }

        if (!connected) {
            showError(
                "Chat is disconnected. Your draft has been preserved."
            );
            return;
        }

        let messageId;

        try {
            messageId = generateMessageId();
        } catch (error) {
            showError(error.message);
            return;
        }

        pendingMessage = {
            id: messageId,
            body,
            sent: false,
        };

        setConnected(true);
        sendPendingMessage();
    });

    listen(input, "keydown", (event) => {
        if (
            event.key === "Enter"
            && !event.shiftKey
            && !event.isComposing
        ) {
            event.preventDefault();
            form.requestSubmit();
        }
    });

    function disposeDirectChat() {
        if (closedByUser) {
            return;
        }

        closedByUser = true;

        if (reconnectTimer !== null) {
            window.clearTimeout(reconnectTimer);
            reconnectTimer = null;
        }

        clearAckTimer();
        clearSyncTimer();

        const previousSocket = socket;

        socket = null;
        connected = false;
        syncInProgress = false;
        syncRequestedCursor = null;

        input.disabled = true;
        sendButton.disabled = true;

        if (previousSocket) {
            previousSocket.close();
        }
    }

    listen(window,
        "pagehide",
        disposeDirectChat,
        { once: true }
    );

    if (window.DecodeChatLifecycle) {
        window.DecodeChatLifecycle.register(
            disposeDirectChat
        );
    }

    scrollToBottom();
    connect();
})();
