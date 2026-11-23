document.addEventListener("DOMContentLoaded", () => {
    const input = document.getElementById("id_avatar");
    const preview = document.getElementById("avatarPreview");
    const placeholder = document.getElementById("avatarPlaceholder");

    if (!input || !preview) return;

    input.addEventListener("change", () => {
        const file = input.files[0];
        if (!file) return;

        if (file.size > 5 * 1024 * 1024) {
            alert("Avatar must be 5 MB or smaller.");
            input.value = "";
            return;
        }

        const url = URL.createObjectURL(file);
        preview.src = url;
        preview.classList.remove("hidden");

        if (placeholder) {
            placeholder.classList.add("hidden");
        }

        preview.onload = () => URL.revokeObjectURL(url);
    });
});
