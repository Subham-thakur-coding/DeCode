document.addEventListener("click", event => {
    const target = event.target.closest("[data-csp-action]");
    if (!target) return;

    if (target.dataset.cspAction === "history-back") {
        window.history.back();
    } else if (target.dataset.cspAction === "reload") {
        window.location.reload();
    }
});

document.addEventListener("submit", event => {
    const form = event.target.closest("form[data-csp-confirm]");
    if (!form) return;

    if (!window.confirm(form.dataset.cspConfirm)) {
        event.preventDefault();
    }
});
