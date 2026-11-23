document.addEventListener("DOMContentLoaded", function () {

    // Show / hide password
    document.querySelectorAll("[data-password-toggle]").forEach(function (button) {

        button.addEventListener("click", function () {

            const input = document.getElementById(button.dataset.passwordToggle);
            const isPassword = input.type === "password";

            input.type = isPassword ? "text" : "password";
            button.textContent = isPassword ? "Hide" : "Show";
            button.setAttribute("aria-pressed", String(isPassword));

        });

    });

    // Registration form validation (UI only)
    const registerForm = document.getElementById("registerForm");
    const registerMessage = document.getElementById("registerMessage");

    if (!registerForm || !registerMessage) {
        return;
    }

    registerForm.addEventListener("submit", function (event) {

        event.preventDefault();

        registerMessage.classList.add("hidden");
        registerMessage.textContent = "";

        if (!registerForm.reportValidity()) {
            return;
        }

        const password = document.getElementById("password1").value;
        const confirmPassword = document.getElementById("password2").value;

        if (password !== confirmPassword) {

            registerMessage.textContent =
                "Your passwords do not match. Please check them and try again.";

            registerMessage.classList.remove("hidden");
            return;

        }

        HTMLFormElement.prototype.submit.call(registerForm);

    });

});
