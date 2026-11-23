(() => {
    const form = document.getElementById("netvibe-newsletter-form");
    if (!form) return;

    const email = document.getElementById("netvibe-newsletter-email");
    const status = document.getElementById("netvibe-newsletter-status");
    const button = form.querySelector('button[type="submit"]');

    form.addEventListener("submit", async (event) => {
        event.preventDefault();

        if (!email.checkValidity()) {
            status.textContent = "Please enter a valid email address.";
            status.setAttribute("role", "alert");
            email.focus();
            return;
        }

        button.disabled = true;
        status.textContent = "Submitting your subscription...";
        status.removeAttribute("role");

        try {
            const response = await fetch(form.action, {
                method: "POST",
                body: new FormData(form),
                credentials: "same-origin",
                headers: {
                    "Accept": "text/plain"
                }
            });

            const message = await response.text();

            status.textContent = message ||
                "Unable to complete your request. Please try again.";

            status.setAttribute("role", "status");

            if (response.ok) {
                email.value = "";
            }
        } catch (error) {
            status.textContent =
                "Connection failed. Please try again later.";
            status.setAttribute("role", "alert");
        } finally {
            button.disabled = false;
        }
    });
})();
