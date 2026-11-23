(() => {
        const passwordInput = document.getElementById("password");
        const toggleButton = document.getElementById("toggle-password");
        const openIcon = document.getElementById("eye-open");
        const closedIcon = document.getElementById("eye-closed");

        if (!passwordInput || !toggleButton) return;

        toggleButton.addEventListener("click", () => {
            const currentlyHidden = passwordInput.type === "password";

            passwordInput.type = currentlyHidden ? "text" : "password";

            toggleButton.setAttribute(
                "aria-label",
                currentlyHidden ? "Hide password" : "Show password"
            );

            toggleButton.setAttribute(
                "aria-pressed",
                String(currentlyHidden)
            );

            openIcon?.classList.toggle("hidden", currentlyHidden);
            closedIcon?.classList.toggle("hidden", !currentlyHidden);
        });
    })();
