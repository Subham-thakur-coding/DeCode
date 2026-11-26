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

    async function postForm(url, body, json = false) {
        const response = await fetch(url, {
            method: "POST",
            credentials: "same-origin",
            body: body,
            headers: {
                "Accept": "application/json",
                "X-Requested-With": "XMLHttpRequest",
                "X-CSRFToken": csrfToken(),
                ...(json ? {"Content-Type": "application/json"} : {})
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

            throw new Error(message || data.error || "Request failed. Please try again.");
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

        body.append(header);

        if (comment.content) {
            body.append(content);
        }

        if (comment.gif_url && validGifUrl(comment.gif_url)) {
            const image = document.createElement("img");
            image.className = "dc-comment-gif";
            image.alt = "GIF comment";
            image.loading = "lazy";
            image.referrerPolicy = "no-referrer";
            image.src = comment.gif_url;
            body.append(image);
        }

        const reactions = document.createElement("div");
        reactions.className = "dc-comment-reactions";

        const likeTemplate =
            commentsList?.dataset.commentLikeUrlTemplate;

        if (
            likeTemplate &&
            Number.isSafeInteger(Number(comment.id)) &&
            Number(comment.id) > 0
        ) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "dc-comment-like";
            button.dataset.commentLikeUrl = likeTemplate.replace(
                /\/0\/like\/$/,
                "/" + encodeURIComponent(comment.id) + "/like/"
            );

            const label = document.createElement("span");
            label.dataset.commentLikeLabel = "";

            const count = document.createElement("span");
            count.dataset.commentLikeCount = "";

            button.append(label, count);
            renderCommentLike(
                button,
                comment.liked === true,
                comment.like_count || 0
            );

            reactions.append(button);
            body.append(reactions);
        }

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
                const textarea = commentForm.querySelector(
                    "textarea[name='content']"
                );

                const content = textarea.value.trim();

                if (!content && !selectedGif) {
                    throw new Error("Write a comment or select a GIF.");
                }

                const data = selectedGif
                    ? await postForm(
                        commentForm.dataset.gifCommentUrl,
                        JSON.stringify({
                            content: content,
                            gif_url: selectedGif,
                            selection_token: selectedGifToken
                        }),
                        true
                    )
                    : await postForm(
                        commentForm.action,
                        new FormData(commentForm)
                    );

                const element = createCommentElement(data.comment);
                commentsList.append(element);

                commentCount.textContent = String(data.comment_count);

                commentForm.reset();
                clearSelectedGif();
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


    // COMMENT REACTIONS
    function renderCommentLike(button, liked, count) {
        button.setAttribute("aria-pressed", String(liked));

        button.querySelector(
            "[data-comment-like-label]"
        ).textContent = liked ? "\u2665 Liked" : "\u2661 Like";

        button.querySelector(
            "[data-comment-like-count]"
        ).textContent = String(count);
    }

    if (commentsList) {
        commentsList.addEventListener("click", async (event) => {
            const button = event.target.closest(
                "button[data-comment-like-url]"
            );

            if (!button || button.disabled) return;

            button.disabled = true;

            try {
                const endpoint = new URL(
                    button.dataset.commentLikeUrl,
                    window.location.origin
                );

                if (endpoint.origin !== window.location.origin) {
                    throw new Error("Invalid comment endpoint.");
                }

                const data = await postForm(
                    endpoint.href,
                    new URLSearchParams()
                );

                renderCommentLike(
                    button,
                    data.liked === true,
                    data.like_count
                );
            } catch (error) {
                announce(error.message);
            } finally {
                button.disabled = false;
            }
        });
    }

    // COMMENT EMOJI PICKER
    const commentTextarea = commentForm?.querySelector(
        "textarea[name='content']"
    );

    const emojiToggle = document.getElementById(
        "dc-comment-emoji-toggle"
    );

    const emojiPanel = document.getElementById(
        "dc-comment-emojis"
    );

    const emojiCodes = [
        0x1F600, 0x1F603, 0x1F604, 0x1F601,
        0x1F606, 0x1F605, 0x1F602, 0x1F642,
        0x1F643, 0x1F609, 0x1F60A, 0x1F60D,
        0x1F970, 0x1F618, 0x1F60E, 0x1F913,
        0x1F914, 0x1F928, 0x1F610, 0x1F611,
        0x1F62E, 0x1F62F, 0x1F632, 0x1F622,
        0x1F62D, 0x1F621, 0x1F973, 0x1F929,
        0x1F44D, 0x1F44E, 0x1F44F, 0x1F64C,
        0x1F64F, 0x1F4AA, 0x1F91D, 0x1F44B,
        0x1F680, 0x1F525, 0x1F389, 0x1F38A,
        0x1F4AF, 0x2705, 0x274C, 0x2B50,
        0x2764, 0x1F499, 0x1F49C, 0x1F49A,
        0x1F4BB, 0x1F4A1, 0x1F527, 0x2699,
        0x1F4DA, 0x1F4DD, 0x1F4C8, 0x1F3AF,
        0x1F30D, 0x1F310, 0x1F512, 0x1F6E1
    ];

    if (commentTextarea && emojiToggle && emojiPanel) {
        emojiCodes.forEach((code) => {
            const emoji = String.fromCodePoint(code);
            const button = document.createElement("button");

            button.type = "button";
            button.textContent = emoji;
            button.setAttribute("aria-label", `Insert ${emoji}`);

            button.addEventListener("click", () => {
                if (commentSubmit?.disabled) return;

                const start = commentTextarea.selectionStart;
                const end = commentTextarea.selectionEnd;

                const length =
                    commentTextarea.value.length -
                    (end - start) +
                    emoji.length;

                if (length > 2000) {
                    announce("Maximum comment length reached.");
                    return;
                }

                commentTextarea.setRangeText(
                    emoji,
                    start,
                    end,
                    "end"
                );

                commentTextarea.dispatchEvent(
                    new Event("input", {bubbles: true})
                );

                commentTextarea.focus();
            });

            emojiPanel.append(button);
        });

        emojiToggle.addEventListener("click", () => {
            emojiPanel.hidden = !emojiPanel.hidden;

            emojiToggle.setAttribute(
                "aria-expanded",
                String(!emojiPanel.hidden)
            );
        });
    }

    // GIF COMPOSER FOUNDATION
    let selectedGif = "";
    let selectedGifToken = "";

    const gifPreview = document.getElementById(
        "dc-selected-gif"
    );

    const gifImage = document.getElementById(
        "dc-selected-gif-image"
    );

    const removeGif = document.getElementById(
        "dc-remove-gif"
    );

    function validGifUrl(value) {
        if (
            typeof value !== "string" ||
            value.length > 1000 ||
            !/^https:\/\/(?:static\.klipy\.com|media\.tenor\.com|media1\.tenor\.com)\/[A-Za-z0-9_./-]+\.gif$/i.test(value)
        ) {
            return false;
        }

        if (value.split("/").includes("..")) {
            return false;
        }

        try {
            const url = new URL(value);

            return url.protocol === "https:" &&
                [
                    "static.klipy.com",
                    "media.tenor.com",
                    "media1.tenor.com"
                ].includes(url.hostname) &&
                !url.username &&
                !url.password &&
                !url.port &&
                !url.search &&
                !url.hash;
        } catch {
            return false;
        }
    }

    function clearSelectedGif() {
        selectedGif = "";
        selectedGifToken = "";

        if (gifPreview) gifPreview.hidden = true;

        if (gifImage) gifImage.removeAttribute("src");

        if (commentTextarea) commentTextarea.required = true;
    }

    if (removeGif) {
        removeGif.addEventListener("click", () => {
            if (commentSubmit?.disabled) return;
            clearSelectedGif();
        });
    }

    if (commentForm) {
        commentForm.addEventListener(
            "decode:gif-selected",
            (event) => {
                if (commentSubmit?.disabled) return;

                const url = event.detail?.url;
                const token = event.detail?.token;

                if (
                    !validGifUrl(url) ||
                    typeof token !== "string" ||
                    !token ||
                    token.length > 4096
                ) {
                    announce("Invalid GIF selection.");
                    return;
                }

                if (!gifPreview || !gifImage || !commentTextarea) {
                    return;
                }

                selectedGif = url;
                selectedGifToken = token;
                gifImage.src = url;
                gifPreview.hidden = false;
                commentTextarea.required = false;

                announce("GIF selected.");
            }
        );
    }

    updateEmptyState();
})();
