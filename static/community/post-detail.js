(() => {
    "use strict";

    const status = document.getElementById("community-action-status");
    const likeForm = document.getElementById("post-detail-like-form");
    const likeButton = document.getElementById("post-detail-like-button");
    const likeLabel = document.getElementById("post-detail-like-label");
    const likeCount = document.getElementById("post-detail-like-count");
    const shareButton = document.getElementById("post-detail-share-button");

    const commentForm = document.getElementById("community-comment-form");
    const commentSubmit = document.getElementById("community-comment-submit");
    const commentsList = document.getElementById("community-comments-list");
    const commentsEmpty = document.getElementById("community-comments-empty");
    const commentCount = document.getElementById("post-detail-comment-count");

    function announce(message) {
        if (status) {
            status.textContent = message;
        }
    }

    function updateEmptyState() {
        if (!commentsList || !commentsEmpty) return;

        commentsEmpty.classList.toggle(
            "hidden",
            commentsList.querySelectorAll(".community-comment").length > 0
        );
    }

    function csrfToken() {
        return commentForm?.querySelector(
            'input[name="csrfmiddlewaretoken"]'
        )?.value || document.querySelector(
            'input[name="csrfmiddlewaretoken"]'
        )?.value || "";
    }

    async function postForm(url, body) {
        const response = await fetch(url, {
            method: "POST",
            credentials: "same-origin",
            body: body,
            headers: {
                "Accept": "application/json",
                "X-Requested-With": "XMLHttpRequest",
                "X-CSRFToken": csrfToken()
            }
        });

        if (response.redirected) {
            window.location.assign(response.url);
            throw new Error("Authentication required.");
        }

        const contentType = response.headers.get("content-type") || "";

        if (!contentType.includes("application/json")) {
            throw new Error("Unexpected server response.");
        }

        const data = await response.json();

        if (!response.ok || !data.success) {
            const message = data.errors?.content
                ?.map((item) => item.message)
                .join(" ");

            throw new Error(message || "Request failed. Please try again.");
        }

        return data;
    }

    // LIKE / UNLIKE
    if (likeForm && likeButton && likeLabel && likeCount) {
        likeForm.addEventListener("submit", async (event) => {
            event.preventDefault();

            if (likeButton.disabled) return;

            likeButton.disabled = true;
            likeButton.classList.add("opacity-60");

            try {
                const data = await postForm(
                    likeForm.action,
                    new FormData(likeForm)
                );

                likeLabel.textContent = data.liked ? "♥ Liked" : "♡ Like";
                likeCount.textContent = String(data.like_count);
                likeButton.setAttribute("aria-pressed", String(data.liked));

                likeButton.classList.toggle("bg-rose-500/10", data.liked);
                likeButton.classList.toggle("text-rose-300", data.liked);
                likeButton.classList.toggle("border", !data.liked);
                likeButton.classList.toggle("border-white/10", !data.liked);
                likeButton.classList.toggle("text-slate-300", !data.liked);
                likeButton.classList.toggle("hover:bg-white/5", !data.liked);

                announce(data.liked ? "Post liked." : "Like removed.");
            } catch (error) {
                announce(error.message);
            } finally {
                likeButton.disabled = false;
                likeButton.classList.remove("opacity-60");
            }
        });
    }

    // SHARE POST
    if (shareButton) {
        shareButton.addEventListener("click", async () => {
            const url = window.location.href.split("#")[0];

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
                if (error.name !== "AbortError") {
                    announce("Unable to share. Please copy the page URL.");
                }
            }
        });
    }

    // BUILD A NEW COMMENT SAFELY
    function createCommentElement(comment) {
        const article = document.createElement("article");
        article.className =
            "community-comment rounded-2xl border border-white/[0.07] " +
            "bg-[#080D19] p-5";
        article.dataset.commentId = String(comment.id);

        const wrapper = document.createElement("div");
        wrapper.className = "flex items-start gap-3";

        const avatar = document.createElement("div");
        avatar.className =
            "flex h-10 w-10 shrink-0 items-center justify-center " +
            "rounded-xl bg-indigo-500/10 text-sm font-bold text-indigo-300";
        avatar.textContent = (comment.author_name || "?")
            .charAt(0).toUpperCase();

        const body = document.createElement("div");
        body.className = "min-w-0 flex-1";

        const header = document.createElement("div");
        header.className =
            "flex flex-wrap items-center justify-between gap-2";

        const author = document.createElement("strong");
        author.className = "text-sm font-bold text-white";
        author.textContent = comment.author_name;

        const time = document.createElement("time");
        time.className = "text-xs text-slate-500";
        time.textContent = "Just now";
        time.dateTime = comment.created_at;

        header.append(author, time);

        const content = document.createElement("p");
        content.className =
            "mt-3 whitespace-pre-wrap break-words text-sm leading-7 text-slate-300";
        content.textContent = comment.content;

        body.append(header, content);

        // Newly created AJAX comments need the same report action
        // as comments rendered by Django on initial page load.
        const reportUrlTemplate = commentsList?.dataset.commentReportUrlTemplate;
        if (reportUrlTemplate && Number.isSafeInteger(Number(comment.id)) && Number(comment.id) > 0) {
            const reportLink = document.createElement("a");
            reportLink.href = reportUrlTemplate.replace(/\/0\/$/, "/" + encodeURIComponent(comment.id) + "/");
            reportLink.className =
                "mt-4 inline-block text-xs font-semibold text-amber-300 " +
                "transition hover:text-amber-200 " +
                "focus-visible:outline-none focus-visible:ring-2 " +
                "focus-visible:ring-cyan-400";
            reportLink.textContent = "Report Comment";
            body.append(reportLink);
        }

        if (comment.can_delete && commentForm) {
            const deleteForm = document.createElement("form");
            deleteForm.method = "post";
            deleteForm.className =
                "community-comment-delete-form mt-4";

            deleteForm.action =
                commentForm.action + encodeURIComponent(comment.id) + "/delete/";

            const csrf = document.createElement("input");
            csrf.type = "hidden";
            csrf.name = "csrfmiddlewaretoken";
            csrf.value = csrfToken();

            const deleteButton = document.createElement("button");
            deleteButton.type = "submit";
            deleteButton.className =
                "text-xs font-semibold text-rose-300 " +
                "transition hover:text-rose-200";
            deleteButton.textContent = "Delete Comment";

            deleteForm.append(csrf, deleteButton);
            body.append(deleteForm);
        }

        wrapper.append(avatar, body);
        article.append(wrapper);

        return article;
    }

    // ADD COMMENT WITHOUT RELOADING
    if (commentForm && commentSubmit && commentsList) {
        commentForm.addEventListener("submit", async (event) => {
            event.preventDefault();

            if (commentSubmit.disabled) return;

            commentSubmit.disabled = true;
            commentSubmit.textContent = "Posting...";

            try {
                const data = await postForm(
                    commentForm.action,
                    new FormData(commentForm)
                );

                const element = createCommentElement(data.comment);
                commentsList.append(element);

                commentCount.textContent = String(data.comment_count);

                commentForm.reset();
                updateEmptyState();
                announce("Comment posted successfully.");
            } catch (error) {
                announce(error.message);
            } finally {
                commentSubmit.disabled = false;
                commentSubmit.textContent = "Post Comment";
            }
        });
    }

    // DELETE OWN COMMENT WITHOUT RELOADING
    if (commentsList) {
        commentsList.addEventListener("submit", async (event) => {
            const form = event.target.closest(
                ".community-comment-delete-form"
            );

            if (!form) return;

            event.preventDefault();

            if (!window.confirm("Delete this comment permanently?")) {
                return;
            }

            const button = form.querySelector('button[type="submit"]');
            if (!button || button.disabled) return;

            button.disabled = true;
            button.textContent = "Deleting...";

            try {
                const data = await postForm(
                    form.action,
                    new FormData(form)
                );

                const article = form.closest(".community-comment");

                if (article) {
                    article.remove();
                }

                commentCount.textContent = String(data.comment_count);
                updateEmptyState();
                announce("Comment deleted successfully.");
            } catch (error) {
                announce(error.message);
                button.disabled = false;
                button.textContent = "Delete Comment";
            }
        });
    }

    updateEmptyState();
})();
