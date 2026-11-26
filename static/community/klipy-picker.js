(() => {
    "use strict";

    const form = document.getElementById(
        "community-comment-form"
    );

    if (!form) return;

    const toggle = document.getElementById(
        "dc-comment-gif-toggle"
    );

    const panel = document.getElementById(
        "dc-comment-gif-panel"
    );

    const searchInput = document.getElementById(
        "dc-gif-search-input"
    );

    const searchButton = document.getElementById(
        "dc-gif-search-button"
    );

    const trendingButton = document.getElementById(
        "dc-gif-trending-button"
    );

    const status = document.getElementById(
        "dc-gif-status"
    );

    const results = document.getElementById(
        "dc-gif-results"
    );

    const submit = document.getElementById(
        "community-comment-submit"
    );

    if (
        !toggle ||
        !panel ||
        !searchInput ||
        !searchButton ||
        !trendingButton ||
        !status ||
        !results
    ) {
        return;
    }

    let endpoint;

    try {
        endpoint = new URL(
            form.dataset.gifSearchUrl,
            window.location.origin
        );

        if (endpoint.origin !== window.location.origin) {
            throw new Error("Invalid endpoint.");
        }
    } catch {
        toggle.disabled = true;
        return;
    }

    let busy = false;
    let loaded = false;

    function announce(message) {
        status.textContent = message;
    }

    function csrfToken() {
        return form.querySelector(
            "input[name='csrfmiddlewaretoken']"
        )?.value || "";
    }

    function validGifUrl(value) {
        if (
            typeof value !== "string" ||
            value.length > 1000 ||
            !/^https:\/\/static\.klipy\.com\/[A-Za-z0-9_./-]+\.gif$/i.test(value) ||
            value.split("/").includes("..")
        ) {
            return false;
        }

        try {
            const url = new URL(value);

            return (
                url.protocol === "https:" &&
                url.hostname === "static.klipy.com" &&
                !url.username &&
                !url.password &&
                !url.port &&
                !url.search &&
                !url.hash
            );
        } catch {
            return false;
        }
    }

    function setPanel(open) {
        panel.hidden = !open;

        toggle.setAttribute(
            "aria-expanded",
            String(open)
        );
    }

    function setBusy(value) {
        busy = value;

        searchButton.disabled = value;
        trendingButton.disabled = value;

        results.setAttribute(
            "aria-busy",
            String(value)
        );
    }

    function renderResults(items) {
        results.replaceChildren();

        let count = 0;

        for (const item of items.slice(0, 8)) {
            if (
                !item ||
                !validGifUrl(item.preview_url) ||
                !validGifUrl(item.gif_url) ||
                typeof item.selection_token !== "string" ||
                !item.selection_token ||
                item.selection_token.length > 4096
            ) {
                continue;
            }

            const title = typeof item.title === "string"
                ? item.title.slice(0, 120)
                : "GIF";

            const button = document.createElement(
                "button"
            );

            button.type = "button";

            button.setAttribute(
                "aria-label",
                "Select " + title
            );

            button.title = title;

            const image = document.createElement(
                "img"
            );

            image.alt = title;
            image.loading = "lazy";
            image.referrerPolicy = "no-referrer";

            image.addEventListener("error", () => {
                button.remove();

                if (!results.children.length) {
                    announce(
                        "GIF previews unavailable. Try another search."
                    );
                }
            });

            image.src = item.preview_url;

            button.append(image);

            button.addEventListener("click", () => {
                if (busy || submit?.disabled) return;

                form.dispatchEvent(
                    new CustomEvent(
                        "decode:gif-selected",
                        {
                            detail: {
                                url: item.gif_url,
                                token: item.selection_token
                            }
                        }
                    )
                );

                setPanel(false);
                toggle.focus();
            });

            results.append(button);
            count += 1;
        }

        announce(
            count
                ? "Select a GIF to add to your comment."
                : "No GIFs found. Try another search."
        );
    }

    async function loadGifs(mode) {
        if (busy) return;

        const query = mode === "search"
            ? searchInput.value.trim()
            : "";

        if (mode === "search" && !query) {
            announce("Enter a GIF search term.");
            searchInput.focus();
            return;
        }

        if (query.length > 80) {
            announce("Search terms must be 80 characters or fewer.");
            return;
        }

        const token = csrfToken();

        if (!token) {
            announce("Session unavailable. Refresh the page.");
            return;
        }

        setBusy(true);
        results.replaceChildren();
        announce("Loading GIFs...");

        const controller = new AbortController();

        const timeout = window.setTimeout(
            () => controller.abort(),
            20000
        );

        try {
            const response = await fetch(
                endpoint.href,
                {
                    method: "POST",
                    credentials: "same-origin",
                    cache: "no-store",
                    redirect: "error",
                    signal: controller.signal,
                    headers: {
                        "Accept": "application/json",
                        "Content-Type":
                            "application/x-www-form-urlencoded",
                        "X-CSRFToken": token,
                        "X-Requested-With": "XMLHttpRequest"
                    },
                    body: new URLSearchParams({
                        mode,
                        query
                    })
                }
            );

            const data = await response.json();

            if (
                !response.ok ||
                data.success !== true ||
                !Array.isArray(data.results)
            ) {
                throw new Error(
                    typeof data.error === "string"
                        ? data.error
                        : "GIF search unavailable."
                );
            }

            renderResults(data.results);
            loaded = true;

        } catch (error) {
            announce(
                error.name === "AbortError"
                    ? "GIF search timed out. Please retry."
                    : error instanceof SyntaxError
                        ? "GIF search unavailable. Please retry."
                        : error.message || "GIF search unavailable."
            );

        } finally {
            window.clearTimeout(timeout);
            setBusy(false);
        }
    }

    toggle.addEventListener("click", () => {
        const open = panel.hidden;

        setPanel(open);

        if (open && !loaded) {
            loadGifs("trending");
        }
    });

    searchButton.addEventListener("click", () => {
        loadGifs("search");
    });

    trendingButton.addEventListener("click", () => {
        searchInput.value = "";
        loadGifs("trending");
    });

    searchInput.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            event.preventDefault();
            loadGifs("search");
        }
    });

    panel.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            event.preventDefault();
            setPanel(false);
            toggle.focus();
        }
    });
})();
