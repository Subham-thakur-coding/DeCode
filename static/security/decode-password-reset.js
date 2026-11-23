function togglePassword(inputId, eyeId, eyeOffId) {
        const input = document.getElementById(inputId);
        const eye = document.getElementById(eyeId);
        const eyeOff = document.getElementById(eyeOffId);

        if (!input || !eye || !eyeOff) return;

        const isPassword = input.type === "password";
        input.type = isPassword ? "text" : "password";
        eye.classList.toggle("hidden", !isPassword);
        eyeOff.classList.toggle("hidden", isPassword);
    }

document.querySelectorAll("[data-csp-password]").forEach(button => {
    button.addEventListener("click", () => {
        togglePassword(
            button.dataset.cspPassword,
            button.dataset.cspEye,
            button.dataset.cspEyeOff
        );
    });
});
