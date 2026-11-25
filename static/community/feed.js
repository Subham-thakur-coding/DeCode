(() => {
        const status = document.getElementById("community-action-status");

        function announce(message) {
            if (status) {
                status.textContent = message;
            }
        }

        document.querySelectorAll(".community-like-form").forEach((form) => {
            form.addEventListener("submit", async (event) => {
                event.preventDefault();

                const button = form.querySelector(".community-like-button");
                const label = form.querySelector(".community-like-label");
                const count = form.querySelector(".community-like-count");

                if (!button || button.disabled) return;

                button.disabled = true;
                button.classList.add("opacity-60", "cursor-wait");

                try {
                    const response = await fetch(form.action, {
                        method: "POST",
                        body: new FormData(form),
                        credentials: "same-origin",
                        headers: {
                            "Accept": "application/json",
                            "X-Requested-With": "XMLHttpRequest"
                        }
                    });

                    if (response.redirected) {
                        window.location.assign(response.url);
                        return;
                    }

                    if (!response.ok) {
                        throw new Error("Like request failed.");
                    }

                    const data = await response.json();

                    if (data.success !== true) {
                        throw new Error("Unexpected response.");
                    }

                    button.dataset.liked = String(data.liked);
                    button.setAttribute("aria-pressed", String(data.liked));

                    label.textContent = data.liked ? "Liked" : "Like";
                    count.textContent = String(data.like_count);

                    button.classList.toggle("bg-rose-500/10", data.liked);
                    button.classList.toggle("text-rose-300", data.liked);

                    button.classList.toggle("text-slate-400", !data.liked);
                    button.classList.toggle("hover:bg-white/5", !data.liked);
                    button.classList.toggle("hover:text-rose-300", !data.liked);

                    announce(
                        data.liked
                            ? "Post liked successfully."
                            : "Like removed successfully."
                    );
                } catch (error) {
                    announce("Unable to update your like. Please try again.");
                } finally {
                    button.disabled = false;
                    button.classList.remove("opacity-60", "cursor-wait");
                }
            });
        });

        document.querySelectorAll(".community-share-button").forEach((button) => {
            button.addEventListener("click", async () => {
                const path = button.dataset.shareUrl;
                if (!path) return;

                const url = new URL(path, window.location.origin).href;

                try {
                    if (navigator.share) {
                        await navigator.share({
                            title: "DeCode Community Post",
                            url: url
                        });
                        return;
                    }

                    await navigator.clipboard.writeText(url);
                    announce("Post link copied to clipboard.");
                } catch (error) {
                    if (error.name === "AbortError") return;

                    announce(
                        "Unable to share automatically. Open the post and copy its URL."
                    );
                }
            });
        });
    })();
