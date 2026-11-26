(() => {
    "use strict";

    const byId = id => document.getElementById(id);

    const root = byId("decode-floating-chat");

    if (!root) {
        return;
    }

    const launch = byId("dfc-launch");
    const popup = byId("dfc-window");
    const directory = byId("dfc-directory");
    const panel = byId("dfc-panel");
    const status = byId("dfc-status");
    const title = byId("dfc-title");
    const back = byId("dfc-back");
    const expand = byId("dfc-expand");
    const search = byId("dfc-search");
    const list = byId("dfc-conversations");
    const assets = byId("dfc-assets");

    const lifecycle = window.DecodeChatLifecycle;

    if (!lifecycle || !window.DecodeChatSession) {
        launch.disabled = true;
        return;
    }

    const inboxUrl = expand.href;

    let generation = 0;
    let request = null;
    let current = null;
    let conversations = [];
    let busy = false;

    function sameOrigin(value) {
        const url = new URL(value, location.origin);

        if (
            url.origin !== location.origin
            || url.username
            || url.password
        ) {
            throw new Error("Invalid messaging URL.");
        }

        return url.href;
    }

    function showStatus(message) {
        status.textContent = message || "";
        status.hidden = !message;
    }

    function setBusy(value) {
        busy = value;

        back.disabled = value;
        byId("dfc-close").disabled = value;

        root.setAttribute(
            "aria-busy",
            String(value)
        );
    }

    function setVisible(visible) {
        popup.hidden = !visible;

        launch.setAttribute(
            "aria-expanded",
            String(visible)
        );
    }

    function cancelRequest() {
        generation++;

        if (request) {
            request.abort();
            request = null;
        }
    }

    function disposePanel() {
        lifecycle.dispose();

        panel.replaceChildren();
        panel.hidden = true;

        current = null;
    }

    function resetDirectory() {
        directory.hidden = false;
        back.hidden = true;
        title.textContent = "Messages";
        expand.href = inboxUrl;
    }

    function renderConversations() {
        list.replaceChildren();

        const query = search.value
            .trim()
            .toLocaleLowerCase();

        let count = 0;

        for (const item of conversations) {
            if (
                !item.name.toLocaleLowerCase()
                    .includes(query)
            ) {
                continue;
            }

            const button = document.createElement(
                "button"
            );

            button.type = "button";
            button.className = "dfc-conversation";

            const avatar = document.createElement(
                "span"
            );

            avatar.className = "dfc-avatar";
            avatar.textContent = (
                Array.from(item.name)[0] || "?"
            ).toUpperCase();

            const name = document.createElement(
                "span"
            );

            name.className = "dfc-name";
            name.textContent = item.name;

            button.append(avatar, name);

            button.addEventListener("click", () => {
                if (!busy) {
                    openConversation(item);
                }
            });

            list.append(button);
            count++;
        }

        if (!count) {
            const empty = document.createElement("p");

            empty.className = "dfc-empty";

            empty.textContent = conversations.length
                ? "No matching conversations."
                : "No direct conversations yet. Open all messages to start one.";

            list.append(empty);
        }
    }

    async function loadDirectory() {
        if (busy) {
            return;
        }

        cancelRequest();
        disposePanel();
        resetDirectory();

        conversations = [];
        list.replaceChildren();

        const version = generation;

        request = new AbortController();

        setBusy(true);
        showStatus("Loading conversations...");

        try {
            const response = await fetch(
                sameOrigin(root.dataset.listUrl),
                {
                    credentials: "same-origin",
                    cache: "no-store",
                    redirect: "error",
                    signal: request.signal,
                    headers: {
                        Accept: "application/json"
                    }
                }
            );

            if (!response.ok) {
                throw new Error("Conversation request failed.");
            }

            const data = await response.json();

            if (version !== generation) {
                return;
            }

            if (
                data.success !== true
                || !Array.isArray(data.conversations)
            ) {
                throw new Error("Invalid conversation response.");
            }

            conversations = data.conversations
                .slice(0, 50)
                .filter(item => (
                    Number.isSafeInteger(item.id)
                    && item.id > 0
                    && typeof item.name === "string"
                    && typeof item.url === "string"
                ));

            renderConversations();

            showStatus(
                data.has_more
                    ? "Showing 50 recent conversations."
                    : ""
            );

        } catch {
            if (version === generation) {
                showStatus(
                    "Could not load conversations. Close and reopen to retry."
                );
            }

        } finally {
            if (version === generation) {
                request = null;
                setBusy(false);
            }
        }
    }

    function loadScript(value) {
        return new Promise((resolve, reject) => {
            const script = document.createElement(
                "script"
            );

            script.src = sameOrigin(value);
            script.async = false;

            script.onload = () => {
                script.remove();
                resolve();
            };

            script.onerror = () => {
                script.remove();
                reject(new Error(
                    "Chat component could not load."
                ));
            };

            document.head.append(script);
        });
    }

    async function openConversation(item) {
        if (busy) {
            return;
        }

        cancelRequest();
        disposePanel();

        const version = generation;

        request = new AbortController();

        setBusy(true);
        showStatus("Opening conversation...");

        try {
            const endpoint = root.dataset.panelUrl.replace(
                "/123456789/panel/",
                "/" + item.id + "/panel/"
            );

            const response = await fetch(
                sameOrigin(endpoint),
                {
                    credentials: "same-origin",
                    cache: "no-store",
                    redirect: "error",
                    signal: request.signal,
                    headers: {
                        Accept: "text/html"
                    }
                }
            );

            if (
                !response.ok
                || !(response.headers.get("Content-Type") || "")
                    .includes("text/html")
            ) {
                throw new Error("Conversation unavailable.");
            }

            const html = await response.text();

            if (version !== generation) {
                return;
            }

            const parsed = new DOMParser()
                .parseFromString(html, "text/html");

            const fragment = parsed.querySelector(
                ".decode-floating-panel"
            );

            if (
                !fragment
                || fragment.dataset.floatingConversationId
                    !== String(item.id)
            ) {
                throw new Error("Invalid chat panel.");
            }

            for (const script of fragment.querySelectorAll("script")) {
                if (
                    script.type !== "application/json"
                    || script.hasAttribute("src")
                ) {
                    throw new Error("Unexpected panel script.");
                }
            }

            for (const element of fragment.querySelectorAll("*")) {
                for (const attribute of element.attributes) {
                    if (
                        attribute.name.toLowerCase()
                            .startsWith("on")
                    ) {
                        throw new Error("Unexpected event handler.");
                    }
                }
            }

            for (const element of fragment.querySelectorAll("[id]")) {
                if (document.getElementById(element.id)) {
                    throw new Error("Duplicate chat element.");
                }
            }

            panel.replaceChildren(
                document.importNode(fragment, true)
            );

            lifecycle.begin();

            current = item;

            directory.hidden = true;
            panel.hidden = false;
            back.hidden = false;

            title.textContent = item.name;
            expand.href = sameOrigin(item.url);

            for (const key of [
                "renderer",
                "actions",
                "media",
                "composer",
                "direct"
            ]) {
                await loadScript(assets.dataset[key]);
            }

            showStatus("");

        } catch {
            disposePanel();
            resetDirectory();

            showStatus(
                "Could not open this conversation. Try again or use full-page messages."
            );

        } finally {
            request = null;
            setBusy(false);
        }
    }

    launch.addEventListener("click", () => {
        if (!popup.hidden) {
            setVisible(false);
            return;
        }

        setVisible(true);

        if (!current && !busy) {
            loadDirectory();
        }
    });

    byId("dfc-minimize").addEventListener(
        "click",
        () => {
            setVisible(false);
            launch.focus();
        }
    );

    byId("dfc-close").addEventListener(
        "click",
        () => {
            if (busy) {
                return;
            }

            cancelRequest();
            disposePanel();
            resetDirectory();

            conversations = [];
            list.replaceChildren();
            showStatus("");

            setVisible(false);
            launch.focus();
        }
    );

    back.addEventListener("click", () => {
        if (!busy) {
            loadDirectory();
        }
    });

    search.addEventListener(
        "input",
        renderConversations
    );

    window.addEventListener("pagehide", () => {
        cancelRequest();
        disposePanel();
    });
})();
