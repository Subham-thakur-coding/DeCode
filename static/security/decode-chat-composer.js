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


    const form = document.getElementById("message-form");
    const input = document.getElementById("message-input");

    if (!form || !input) {
        return;
    }

    const picker = form.querySelector("[data-decode-emoji-picker]");

    if (!picker) {
        return;
    }

    const toggle = picker.querySelector("[data-emoji-toggle]");
    const panel = picker.querySelector(".decode-emoji-panel");
    const close = picker.querySelector("[data-emoji-close]");
    const grid = picker.querySelector("[data-emoji-grid]");

    const categories = Array.from(
        picker.querySelectorAll("[data-emoji-category]")
    );

    const emojis = Object.freeze({
    "smileys": [
        "\ud83d\ude00",
        "\ud83d\ude03",
        "\ud83d\ude04",
        "\ud83d\ude01",
        "\ud83d\ude06",
        "\ud83d\ude05",
        "\ud83d\ude02",
        "\ud83e\udd23",
        "\ud83d\ude42",
        "\ud83d\ude43",
        "\ud83d\ude09",
        "\ud83d\ude0a",
        "\ud83d\ude07",
        "\ud83e\udd70",
        "\ud83d\ude0d",
        "\ud83e\udd29",
        "\ud83d\ude18",
        "\ud83d\ude0b",
        "\ud83d\ude1c",
        "\ud83e\udd2a",
        "\ud83e\udd14",
        "\ud83e\udd2b",
        "\ud83e\udd2d",
        "\ud83d\ude0e",
        "\ud83e\udd13",
        "\ud83e\uddd0",
        "\ud83d\ude10",
        "\ud83d\ude34",
        "\ud83d\ude2e",
        "\ud83d\ude2f",
        "\ud83d\ude32",
        "\ud83d\ude33",
        "\ud83e\udd7a",
        "\ud83d\ude22",
        "\ud83d\ude2d",
        "\ud83d\ude24",
        "\ud83d\ude20",
        "\ud83d\ude21",
        "\ud83e\udd2f",
        "\ud83d\ude31",
        "\ud83d\ude2c",
        "\ud83d\ude44"
    ],
    "gestures": [
        "\ud83d\udc4d",
        "\ud83d\udc4e",
        "\ud83d\udc4f",
        "\ud83d\ude4c",
        "\ud83e\udd1d",
        "\ud83d\ude4f",
        "\ud83d\udc4b",
        "\ud83e\udd1a",
        "\u270b",
        "\ud83d\udc4c",
        "\u270c\ufe0f",
        "\ud83e\udd1e",
        "\ud83e\udd1f",
        "\ud83e\udd18",
        "\ud83d\udcaa",
        "\ud83d\udc4a",
        "\u270a",
        "\ud83e\udd1b",
        "\ud83e\udd1c",
        "\ud83d\udc48",
        "\ud83d\udc49",
        "\ud83d\udc46",
        "\ud83d\udc47",
        "\u261d\ufe0f",
        "\ud83e\udee1",
        "\ud83e\udef6",
        "\ud83e\udd37",
        "\ud83d\ude4b"
    ],
    "hearts": [
        "\u2764\ufe0f",
        "\ud83e\udde1",
        "\ud83d\udc9b",
        "\ud83d\udc9a",
        "\ud83d\udc99",
        "\ud83d\udc9c",
        "\ud83d\udda4",
        "\ud83e\udd0d",
        "\ud83e\udd0e",
        "\ud83e\ude77",
        "\ud83e\ude75",
        "\ud83e\ude76",
        "\ud83d\udc96",
        "\ud83d\udc97",
        "\ud83d\udc95",
        "\ud83d\udc9e",
        "\ud83d\udc93",
        "\ud83d\udc9d",
        "\ud83d\udc98",
        "\ud83d\udc94",
        "\u2764\ufe0f\u200d\ud83d\udd25"
    ],
    "technology": [
        "\ud83d\udcbb",
        "\ud83d\udda5\ufe0f",
        "\u2328\ufe0f",
        "\ud83d\uddb1\ufe0f",
        "\ud83d\udcf1",
        "\ud83e\udd16",
        "\u2699\ufe0f",
        "\ud83d\udd27",
        "\ud83d\udee0\ufe0f",
        "\ud83d\udd12",
        "\ud83d\udd10",
        "\ud83d\udd11",
        "\ud83d\udca1",
        "\ud83d\ude80",
        "\ud83d\udef0\ufe0f",
        "\ud83c\udf10",
        "\ud83d\udce1",
        "\ud83d\udd0b",
        "\ud83d\udcbe",
        "\ud83d\udcc1",
        "\ud83d\udcc4",
        "\ud83d\udcca",
        "\ud83d\udcc8",
        "\ud83d\udc1b",
        "\ud83e\uddea",
        "\ud83e\udde0",
        "\u26a1",
        "\ud83d\udd0d"
    ],
    "celebration": [
        "\ud83c\udf89",
        "\ud83c\udf8a",
        "\ud83c\udf88",
        "\ud83c\udf81",
        "\ud83c\udfc6",
        "\ud83e\udd47",
        "\ud83c\udfc5",
        "\u2b50",
        "\ud83c\udf1f",
        "\u2728",
        "\ud83d\udd25",
        "\ud83d\udcaf",
        "\ud83c\udfaf",
        "\ud83c\udfae",
        "\ud83c\udfb5",
        "\ud83c\udfb6",
        "\ud83c\udfa7",
        "\ud83c\udfac",
        "\ud83d\udcf8",
        "\u2615",
        "\ud83c\udf55",
        "\ud83c\udf54",
        "\ud83c\udf70",
        "\ud83c\udf08",
        "\ud83c\udf0d",
        "\u2600\ufe0f",
        "\ud83c\udf19",
        "\ud83c\udf93"
    ]
});

    let selectionStart = 0;
    let selectionEnd = 0;

    function rememberSelection() {
        selectionStart = input.selectionStart;
        selectionEnd = input.selectionEnd;
    }

    function closePicker(restoreFocus = false) {
        panel.hidden = true;

        toggle.setAttribute(
            "aria-expanded",
            "false"
        );

        if (restoreFocus && !toggle.disabled) {
            toggle.focus();
        }
    }

    function openPicker() {
        if ((input.disabled || input.readOnly)) {
            return;
        }

        rememberSelection();

        panel.hidden = false;

        toggle.setAttribute(
            "aria-expanded",
            "true"
        );

        const first = grid.querySelector("button");

        if (first) {
            first.focus();
        }
    }

    function insertEmoji(emoji) {
        if ((input.disabled || input.readOnly)) {
            closePicker();
            return;
        }

        const start = Math.min(
            selectionStart,
            input.value.length
        );

        const end = Math.min(
            Math.max(start, selectionEnd),
            input.value.length
        );

        const newLength = (
            input.value.length
            - (end - start)
            + emoji.length
        );

        if (
            input.maxLength >= 0
            && newLength > input.maxLength
        ) {
            return;
        }

        input.setRangeText(
            emoji,
            start,
            end,
            "end"
        );

        input.dispatchEvent(
            new Event("input", {
                bubbles: true
            })
        );

        rememberSelection();

        closePicker();

        input.focus();
    }

    function renderCategory(category) {
        if (
            !Object.prototype.hasOwnProperty.call(
                emojis,
                category
            )
        ) {
            return;
        }

        grid.replaceChildren();

        for (const emoji of emojis[category]) {
            const button = document.createElement("button");

            button.type = "button";
            button.textContent = emoji;

            button.setAttribute(
                "aria-label",
                "Insert " + emoji
            );

            listen(button,
                "click",
                () => insertEmoji(emoji)
            );

            grid.append(button);
        }

        for (const button of categories) {
            button.setAttribute(
                "aria-pressed",
                String(
                    button.dataset.emojiCategory === category
                )
            );
        }
    }

    function syncAvailability() {
        toggle.disabled = (input.disabled || input.readOnly);

        if ((input.disabled || input.readOnly)) {
            closePicker();
        }
    }

    for (const button of categories) {
        listen(button, "click", () => {
            renderCategory(
                button.dataset.emojiCategory
            );
        });
    }

    listen(toggle, "click", () => {
        if (panel.hidden) {
            openPicker();
        } else {
            closePicker();
        }
    });

    listen(close, "click", () => {
        closePicker(true);
    });

    listen(document, "pointerdown", event => {
        if (
            !panel.hidden
            && !picker.contains(event.target)
        ) {
            closePicker();
        }
    });

    listen(picker, "keydown", event => {
        if (
            event.key === "Escape"
            && !panel.hidden
        ) {
            event.preventDefault();
            closePicker(true);
        }
    });

    listen(input,
        "select",
        rememberSelection
    );

    listen(input,
        "input",
        rememberSelection
    );

    listen(input,
        "blur",
        rememberSelection
    );

    const observer = new MutationObserver(
        syncAvailability
    );

    observe(observer, input, {
        attributes: true,
        attributeFilter: ["disabled"]
    });

    listen(form, "submit", () => {
        closePicker();
    });

    renderCategory("smileys");

    syncAvailability();
})();
