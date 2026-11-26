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


    const sidebar = document.querySelector(".decode-chat-sidebar");

    if (!sidebar) {
        return;
    }

    const search = sidebar.querySelector(
        "#decode-conversation-search"
    );

    const filters = Array.from(
        sidebar.querySelectorAll("[data-chat-filter]")
    );

    const conversations = Array.from(
        sidebar.querySelectorAll("[data-chat-kind]")
    );

    const empty = sidebar.querySelector(
        "#decode-chat-no-results"
    );

    if (!search || !empty) {
        return;
    }

    let selected = "all";

    function normalize(value) {
        return String(value || "")
            .normalize("NFKC")
            .trim()
            .toLocaleLowerCase();
    }

    function updateConversations() {
        const query = normalize(search.value);
        let visible = 0;

        for (const conversation of conversations) {
            const name = conversation.querySelector(
                "[data-chat-name]"
            );

            const searchable = normalize(
                (name ? name.textContent : "")
                + " "
                + (conversation.dataset.chatSearch || "")
            );

            const matchesKind = (
                selected === "all"
                || conversation.dataset.chatKind === selected
            );

            const matchesQuery = searchable.includes(query);

            conversation.hidden = !(
                matchesKind && matchesQuery
            );

            if (!conversation.hidden) {
                visible += 1;
            }
        }

        empty.hidden = visible !== 0;

        empty.textContent = conversations.length === 0
            ? "No conversations yet. Start a new conversation."
            : "No matching conversations.";
    }

    for (const filter of filters) {
        listen(filter, "click", () => {
            selected = filter.dataset.chatFilter;

            for (const button of filters) {
                button.setAttribute(
                    "aria-pressed",
                    String(button === filter)
                );
            }

            updateConversations();
        });
    }

    listen(search,
        "input",
        updateConversations
    );

    updateConversations();
})();
