(() => {
    "use strict";

    document.addEventListener("submit", (event) => {
        const form = event.target;

        if (!(form instanceof HTMLFormElement)) {
            return;
        }

        const message = form.dataset.decodeConfirm;

        if (!message || event.defaultPrevented) {
            return;
        }

        if (!window.confirm(message)) {
            event.preventDefault();
        }
    }, true);
})();
