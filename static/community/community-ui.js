(() => {
    "use strict";

    const MAX_PHOTOS = 4;
    const MAX_BYTES = 5000000;

    const allowedTypes = new Set([
        "image/jpeg",
        "image/png",
        "image/webp",
        "image/gif"
    ]);

    const emojis = [
        0x1F600, 0x1F603, 0x1F604, 0x1F601,
        0x1F606, 0x1F605, 0x1F602, 0x1F642,
        0x1F643, 0x1F609, 0x1F60A, 0x1F60D,
        0x1F970, 0x1F618, 0x1F60E, 0x1F913,
        0x1F914, 0x1F928, 0x1F610, 0x1F611,
        0x1F62E, 0x1F62F, 0x1F632, 0x1F622,
        0x1F62D, 0x1F621, 0x1F973, 0x1F929,
        0x1F44D, 0x1F44E, 0x1F44F, 0x1F64C,
        0x1F64F, 0x1F4AA, 0x1F91D, 0x1F44B,
        0x1F680, 0x1F525, 0x1F389, 0x1F38A,
        0x1F4AF, 0x2705, 0x274C, 0x2B50,
        0x2764, 0x1F499, 0x1F49C, 0x1F49A,
        0x1F4BB, 0x1F4A1, 0x1F527, 0x2699,
        0x1F4DA, 0x1F4DD, 0x1F4C8, 0x1F3AF,
        0x1F30D, 0x1F310, 0x1F512, 0x1F6E1
    ];

    document.querySelectorAll(
        "[data-community-composer]"
    ).forEach((form) => {
        const input = form.querySelector(
            "[data-community-photos]"
        );
        const previews = form.querySelector(
            "[data-selected-photos]"
        );
        const status = form.querySelector(
            "[data-community-status]"
        );
        const counter = form.querySelector(
            "[data-photo-counter]"
        );
        const textarea = form.querySelector(
            "textarea[name='content']"
        );
        const emojiButton = form.querySelector(
            "[data-community-emoji]"
        );
        const emojiPanel = form.querySelector(
            "[data-emoji-panel]"
        );

        if (!input || !previews || !textarea) return;

        let selected = [];
        let previewGeneration = 0;

        function retainedCount() {
            return form.querySelectorAll(
                "input[name='retained_photo_ids']:checked"
            ).length;
        }

        function announce(message) {
            status.textContent = message;
        }

        function releasePreviews() {
            previewGeneration++;
        }

        function updateInput() {
            const transfer = new DataTransfer();

            selected.forEach(
                (file) => transfer.items.add(file)
            );

            input.files = transfer.files;
        }

        function render() {
            releasePreviews();

            const generation = previewGeneration;

            previews.replaceChildren();

            counter.textContent =
                `${retainedCount() + selected.length} / 4 photos`;

            selected.forEach((file, index) => {
                const tile = document.createElement("div");
                tile.className = "dc-selected-item";

                const image = document.createElement("img");

                image.alt = `Selected photograph ${index + 1}`;

                const reader = new FileReader();

                reader.addEventListener("load", () => {
                    if (
                        generation !== previewGeneration ||
                        !image.isConnected
                    ) {
                        return;
                    }

                    const result = reader.result;

                    if (
                        typeof result === "string" &&
                        /^data:image\/(jpeg|png|webp|gif);base64,/i.test(result)
                    ) {
                        image.src = result;
                    } else {
                        announce("Photograph preview unavailable.");
                    }
                });

                reader.addEventListener("error", () => {
                    if (generation === previewGeneration) {
                        announce("Could not read the photograph preview.");
                    }
                });

                reader.readAsDataURL(file);

                const remove = document.createElement("button");
                remove.type = "button";
                remove.className = "dc-remove-photo";
                remove.textContent = "\u00D7";
                remove.setAttribute(
                    "aria-label",
                    `Remove photograph ${index + 1}`
                );

                remove.addEventListener("click", () => {
                    selected.splice(index, 1);
                    updateInput();
                    render();
                    announce("");
                });

                tile.append(image, remove);
                previews.append(tile);
            });
        }

        input.addEventListener("change", () => {
            const incoming = Array.from(input.files);

            announce("");

            if (incoming.some((file) =>
                file.size < 1 ||
                file.size > MAX_BYTES ||
                !allowedTypes.has(file.type)
            )) {
                updateInput();
                announce(
                    "Choose JPEG, PNG, WebP or static GIF photographs up to 5 MB each."
                );
                return;
            }

            if (
                retainedCount() +
                selected.length +
                incoming.length > MAX_PHOTOS
            ) {
                updateInput();
                announce(
                    "A post can contain no more than four photographs."
                );
                return;
            }

            selected.push(...incoming);
            updateInput();
            render();
        });

        form.querySelectorAll(
            "input[name='retained_photo_ids']"
        ).forEach((checkbox) => {
            checkbox.addEventListener("change", () => {
                if (
                    retainedCount() + selected.length >
                    MAX_PHOTOS
                ) {
                    checkbox.checked = false;
                    announce(
                        "Remove a selected photograph before keeping this one."
                    );
                } else {
                    announce("");
                }

                render();
            });
        });

        if (emojiButton && emojiPanel) {
            emojis.forEach((code) => {
                const emoji = String.fromCodePoint(code);
                const button = document.createElement("button");

                button.type = "button";
                button.textContent = emoji;
                button.setAttribute(
                    "aria-label",
                    `Insert ${emoji}`
                );

                button.addEventListener("click", () => {
                    const start = textarea.selectionStart;
                    const end = textarea.selectionEnd;

                    const nextLength =
                        textarea.value.length -
                        (end - start) +
                        emoji.length;

                    if (nextLength > 5000) {
                        announce("Maximum post length reached.");
                        return;
                    }

                    textarea.setRangeText(
                        emoji,
                        start,
                        end,
                        "end"
                    );

                    textarea.dispatchEvent(
                        new Event("input", { bubbles: true })
                    );

                    textarea.focus();
                });

                emojiPanel.append(button);
            });

            emojiButton.addEventListener("click", () => {
                emojiPanel.hidden = !emojiPanel.hidden;

                emojiButton.setAttribute(
                    "aria-expanded",
                    String(!emojiPanel.hidden)
                );
            });
        }

        textarea.required = false;

        form.addEventListener("submit", (event) => {
            const total =
                retainedCount() + selected.length;

            if (
                total > MAX_PHOTOS ||
                (!textarea.value.trim() && total === 0)
            ) {
                event.preventDefault();
                announce(
                    total > MAX_PHOTOS
                        ? "Maximum four photographs."
                        : "Write something or add a photograph."
                );
                return;
            }

            announce("Submitting your post...");
        });

        window.addEventListener(
            "pagehide",
            releasePreviews
        );

        render();
    });

    async function getPhotoUrl(tile) {
        const endpoint = new URL(
            tile.dataset.photoUrl,
            window.location.origin
        );

        if (endpoint.origin !== window.location.origin) {
            throw new Error("Invalid photograph endpoint.");
        }

        const response = await fetch(endpoint, {
            credentials: "same-origin",
            cache: "no-store",
            headers: { "Accept": "application/json" }
        });

        if (!response.ok) {
            throw new Error("Photograph unavailable.");
        }

        const data = await response.json();
        const url = new URL(data.preview_url);

        if (
            url.protocol !== "https:" ||
            !url.hostname.endsWith(".r2.cloudflarestorage.com") ||
            url.username ||
            url.password ||
            url.port
        ) {
            throw new Error("Invalid photograph URL.");
        }

        return url.href;
    }

    let viewer = null;

    function openViewer(url, alt) {
        if (!viewer) {
            viewer = document.createElement("dialog");
            viewer.className = "dc-photo-viewer";
            viewer.setAttribute(
                "aria-label",
                "Expanded photograph"
            );

            const close = document.createElement("button");
            close.type = "button";
            close.className = "dc-viewer-close";
            close.textContent = "Close";

            close.addEventListener(
                "click",
                () => viewer.close()
            );

            const image = document.createElement("img");
            image.referrerPolicy = "no-referrer";

            viewer.append(close, image);
            document.body.append(viewer);

            viewer.addEventListener("close", () => {
                image.removeAttribute("src");
            });
        }

        const image = viewer.querySelector("img");
        image.alt = alt;
        image.src = url;

        if (!viewer.open) viewer.showModal();
    }

    async function loadPhoto(tile) {
        const image = tile.querySelector("img");
        const placeholder = tile.querySelector(
            ".dc-photo-placeholder"
        );

        try {
            const url = await getPhotoUrl(tile);

            image.referrerPolicy = "no-referrer";

            image.onload = () => {
                image.hidden = false;
                placeholder.hidden = true;
            };

            image.onerror = () => {
                image.hidden = true;
                placeholder.hidden = false;
                placeholder.textContent =
                    "Photograph unavailable. Select to retry.";
            };

            image.src = url;
        } catch {
            placeholder.textContent =
                "Photograph unavailable. Select to retry.";
        }
    }

    const observer = "IntersectionObserver" in window
        ? new IntersectionObserver((entries) => {
            entries.forEach((entry) => {
                if (entry.isIntersecting) {
                    observer.unobserve(entry.target);
                    loadPhoto(entry.target);
                }
            });
        }, { rootMargin: "200px" })
        : null;

    document.querySelectorAll(
        "[data-photo-url]"
    ).forEach((tile) => {
        if (observer) {
            observer.observe(tile);
        } else {
            loadPhoto(tile);
        }

        tile.addEventListener("click", async () => {
            if (tile.disabled) return;

            tile.disabled = true;

            try {
                const url = await getPhotoUrl(tile);

                openViewer(
                    url,
                    tile.querySelector("img").alt
                );
            } catch {
                const placeholder = tile.querySelector(
                    ".dc-photo-placeholder"
                );

                tile.querySelector("img").hidden = true;
                placeholder.hidden = false;
                placeholder.textContent =
                    "Unable to open photograph. Please retry.";
            } finally {
                tile.disabled = false;
            }
        });
    });
})();
