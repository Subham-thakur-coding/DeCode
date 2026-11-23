(() => {
            "use strict";

            // Desktop dropdown controller
            const dropdowns = Array.from(
                document.querySelectorAll(".decode-dropdown")
            );

            function closeDropdowns(except = null) {
                dropdowns.forEach((dropdown) => {
                    if (dropdown === except) return;

                    dropdown.classList.remove("is-open");

                    const trigger = dropdown.querySelector(
                        ".decode-dropdown-trigger"
                    );

                    if (trigger) {
                        trigger.setAttribute("aria-expanded", "false");
                    }
                });
            }

            dropdowns.forEach((dropdown) => {
                const trigger = dropdown.querySelector(
                    ".decode-dropdown-trigger"
                );

                if (!trigger) return;

                trigger.addEventListener("click", () => {
                    const willOpen = !dropdown.classList.contains("is-open");

                    closeDropdowns();

                    if (willOpen) {
                        dropdown.classList.add("is-open");
                        trigger.setAttribute("aria-expanded", "true");
                    }
                });
            });

            document.addEventListener("pointerdown", (event) => {
                if (!event.target.closest(".decode-dropdown")) {
                    closeDropdowns();
                }
            });

            document.addEventListener("keydown", (event) => {
                if (event.key !== "Escape") return;

                const openDropdown = dropdowns.find(
                    (dropdown) => dropdown.classList.contains("is-open")
                );

                if (openDropdown) {
                    const trigger = openDropdown.querySelector(
                        ".decode-dropdown-trigger"
                    );

                    closeDropdowns();

                    if (trigger) trigger.focus();
                }
            });

            // Mobile navigation controller
            const menuButton = document.getElementById("mobile-menu-button");
            const drawer = document.getElementById("mobile-menu");
            const overlay = document.getElementById("mobile-menu-overlay");
            const closeButton = document.getElementById("mobile-menu-close");

            if (!menuButton || !drawer || !overlay || !closeButton) return;

            const desktopQuery = window.matchMedia("(min-width: 1280px)");

            const focusableSelector = [
                'a[href]',
                'button:not([disabled])',
                'input:not([disabled])',
                'select:not([disabled])',
                'textarea:not([disabled])',
                '[tabindex]:not([tabindex="-1"])'
            ].join(",");

            let isOpen = false;
            let lastFocusedElement = null;
            let previousBodyOverflow = "";
            let previousHtmlOverflow = "";

            function openDrawer() {
                if (isOpen || desktopQuery.matches) return;

                closeDropdowns();

                isOpen = true;
                lastFocusedElement = document.activeElement;

                previousBodyOverflow = document.body.style.overflow;
                previousHtmlOverflow =
                    document.documentElement.style.overflow;

                document.body.style.overflow = "hidden";
                document.documentElement.style.overflow = "hidden";

                drawer.removeAttribute("inert");
                drawer.setAttribute("aria-hidden", "false");

                drawer.classList.add("is-open");
                overlay.classList.add("is-open");

                menuButton.setAttribute("aria-expanded", "true");
                menuButton.setAttribute(
                    "aria-label",
                    "Close navigation menu"
                );

                closeButton.focus({ preventScroll: true });
            }

            function closeDrawer(restoreFocus = true) {
                if (!isOpen) return;

                isOpen = false;

                drawer.classList.remove("is-open");
                overlay.classList.remove("is-open");

                menuButton.setAttribute("aria-expanded", "false");
                menuButton.setAttribute(
                    "aria-label",
                    "Open navigation menu"
                );

                document.body.style.overflow = previousBodyOverflow;
                document.documentElement.style.overflow =
                    previousHtmlOverflow;

                if (restoreFocus) {
                    const target =
                        lastFocusedElement instanceof HTMLElement &&
                        lastFocusedElement.isConnected
                            ? lastFocusedElement
                            : menuButton;

                    target.focus({ preventScroll: true });
                } else if (drawer.contains(document.activeElement)) {
                    menuButton.focus({ preventScroll: true });
                }

                drawer.setAttribute("inert", "");
                drawer.setAttribute("aria-hidden", "true");
            }

            menuButton.addEventListener("click", () => {
                if (isOpen) closeDrawer();
                else openDrawer();
            });

            closeButton.addEventListener("click", () => closeDrawer());
            overlay.addEventListener("click", () => closeDrawer());

            document.addEventListener("keydown", (event) => {
                if (!isOpen) return;

                if (event.key === "Escape") {
                    event.preventDefault();
                    closeDrawer();
                    return;
                }

                if (event.key !== "Tab") return;

                const focusable = Array.from(
                    drawer.querySelectorAll(focusableSelector)
                ).filter((element) => (
                    element.getClientRects().length > 0 &&
                    !element.closest("[inert]")
                ));

                if (!focusable.length) {
                    event.preventDefault();
                    drawer.focus();
                    return;
                }

                const first = focusable[0];
                const last = focusable[focusable.length - 1];
                const active = document.activeElement;

                if (!drawer.contains(active)) {
                    event.preventDefault();
                    (event.shiftKey ? last : first).focus();
                    return;
                }

                if (event.shiftKey && active === first) {
                    event.preventDefault();
                    last.focus();
                } else if (!event.shiftKey && active === last) {
                    event.preventDefault();
                    first.focus();
                }
            });

            drawer.querySelectorAll("a[href]").forEach((link) => {
                link.addEventListener("click", () => closeDrawer(false));
            });

            desktopQuery.addEventListener("change", (event) => {
                if (event.matches) closeDrawer(false);
                closeDropdowns();
            });

            drawer.setAttribute("inert", "");
            drawer.setAttribute("aria-hidden", "true");
            menuButton.setAttribute("aria-expanded", "false");
        })();
