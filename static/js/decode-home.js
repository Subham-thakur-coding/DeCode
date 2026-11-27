"use strict";

(() => {
    const root = document.getElementById("decode-home");
    const hero = root ? root.querySelector(".dx-hero") : null;
    const canvas = document.getElementById("dx-network");
    const toggle = document.getElementById("dx-motion-toggle");

    if (!root || !hero || !canvas || !toggle) return;

    const ctx = canvas.getContext("2d");
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");

    let paused = preference.matches;
    let width = 0;
    let height = 0;
    let nodes = [];
    let frame = 0;
    let previous = 0;
    let elapsed = 0;
    let pointer = null;
    let pageVisible = !document.hidden;
    let rootVisible = true;

    const colors = ["#818cf8", "#22d3ee", "#8b5cf6"];

    function resize() {
        if (!ctx) return;

        const bounds = canvas.getBoundingClientRect();

        width = bounds.width;
        height = bounds.height;

        const ratio = Math.min(window.devicePixelRatio || 1, 1.5);

        canvas.width = Math.round(width * ratio);
        canvas.height = Math.round(height * ratio);

        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);

        const count = Math.min(
            78,
            Math.max(24, Math.round(width * height / 17000))
        );

        nodes = Array.from({ length: count }, (_, i) => ({
            x: Math.random() * width,
            y: Math.random() * height,
            vx: (Math.random() - .5) * 19,
            vy: (Math.random() - .5) * 19,
            radius: 1.2 + Math.random() * 1.6,
            color: colors[i % colors.length]
        }));

        draw(0);
    }

    function draw(dt) {
        if (!ctx || !width || !height) return;

        ctx.clearRect(0, 0, width, height);

        const range = width < 700 ? 125 : 190;

        for (const node of nodes) {
            node.x += node.vx * dt;
            node.y += node.vy * dt;

            if (node.x < 0) {
                node.x = 0;
                node.vx = Math.abs(node.vx);
            } else if (node.x > width) {
                node.x = width;
                node.vx = -Math.abs(node.vx);
            }

            if (node.y < 0) {
                node.y = 0;
                node.vy = Math.abs(node.vy);
            } else if (node.y > height) {
                node.y = height;
                node.vy = -Math.abs(node.vy);
            }
        }

        ctx.lineWidth = .8;

        for (let i = 0; i < nodes.length; i++) {
            const a = nodes[i];

            for (let j = i + 1; j < nodes.length; j++) {
                const b = nodes[j];
                const distance = Math.hypot(a.x - b.x, a.y - b.y);

                if (distance > range) continue;

                const opacity = (1 - distance / range) * .48;

                ctx.strokeStyle = `rgba(129,140,248,${opacity})`;
                ctx.beginPath();
                ctx.moveTo(a.x, a.y);
                ctx.lineTo(b.x, b.y);
                ctx.stroke();

                if ((i + j) % 5 === 0) {
                    const progress = (elapsed * .3 + i * .13 + j * .07) % 1;
                    const x = a.x + (b.x - a.x) * progress;
                    const y = a.y + (b.y - a.y) * progress;

                    ctx.fillStyle = "#67e8f9";
                    ctx.beginPath();
                    ctx.arc(x, y, 1.8, 0, Math.PI * 2);
                    ctx.fill();
                }
            }
        }

        for (const node of nodes) {
            ctx.fillStyle = node.color;
            ctx.globalAlpha = .75;
            ctx.beginPath();
            ctx.arc(node.x, node.y, node.radius, 0, Math.PI * 2);
            ctx.fill();
        }

        ctx.globalAlpha = 1;

        if (pointer && !paused) {
            const glow = ctx.createRadialGradient(
                pointer.x, pointer.y, 0,
                pointer.x, pointer.y, 180
            );

            glow.addColorStop(0, "rgba(34,211,238,.12)");
            glow.addColorStop(1, "rgba(34,211,238,0)");

            ctx.fillStyle = glow;
            ctx.fillRect(0, 0, width, height);

            for (const node of nodes) {
                const distance = Math.hypot(
                    pointer.x - node.x,
                    pointer.y - node.y
                );

                if (distance < 160) {
                    ctx.strokeStyle = `rgba(34,211,238,${.5 * (1-distance/160)})`;
                    ctx.beginPath();
                    ctx.moveTo(pointer.x, pointer.y);
                    ctx.lineTo(node.x, node.y);
                    ctx.stroke();
                }
            }
        }
    }

    function active() {
        return !paused && pageVisible && rootVisible;
    }

    function animate(now) {
        frame = 0;

        if (!active() || !ctx) return;

        const dt = previous ? Math.min((now - previous) / 1000, .04) : 0;

        previous = now;
        elapsed += dt;

        draw(dt);

        frame = requestAnimationFrame(animate);
    }

    function sync() {
        root.classList.toggle("dx-paused", paused || !pageVisible);
        hero.classList.toggle("dx-offscreen", !rootVisible);

        toggle.textContent = paused
            ? "Resume animations"
            : "Pause animations";

        toggle.setAttribute("aria-pressed", String(paused));
        toggle.disabled = preference.matches;

        if (preference.matches) {
            toggle.textContent = "Reduced motion enabled";
        }

        if (frame) {
            cancelAnimationFrame(frame);
            frame = 0;
        }

        previous = 0;

        if (active() && ctx) {
            frame = requestAnimationFrame(animate);
        }
    }

    toggle.addEventListener("click", () => {
        if (preference.matches) return;
        paused = !paused;
        sync();
    });

    preference.addEventListener("change", (event) => {
        paused = event.matches;
        sync();
    });

    document.addEventListener("visibilitychange", () => {
        pageVisible = !document.hidden;
        sync();
    });

    hero.addEventListener("pointermove", (event) => {
        if (event.pointerType === "touch" || paused) return;

        const bounds = canvas.getBoundingClientRect();

        pointer = {
            x: event.clientX - bounds.left,
            y: event.clientY - bounds.top
        };
    }, { passive: true });

    hero.addEventListener("pointerleave", () => {
        pointer = null;
    });

    window.addEventListener("resize", resize, { passive: true });

    if ("IntersectionObserver" in window) {
        const observer = new IntersectionObserver((entries) => {
            for (const entry of entries) {
                entry.target.classList.toggle(
                    "dx-offscreen",
                    !entry.isIntersecting
                );
            }
        }, { rootMargin: "40px" });

        root.querySelectorAll("[data-dx-motion]").forEach((element) => {
            element.classList.add("dx-offscreen");
            observer.observe(element);
        });

        const rootObserver = new IntersectionObserver((entries) => {
            rootVisible = entries.some((entry) => entry.isIntersecting);
            sync();
        });

        rootObserver.observe(hero);
    }

    root.querySelectorAll('a[href="#features"]').forEach((link) => {
        link.addEventListener("click", (event) => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;

            const target = document.getElementById("features");

            if (!target) return;

            event.preventDefault();

            target.scrollIntoView({
                behavior: paused || preference.matches ? "auto" : "smooth",
                block: "start"
            });

            target.setAttribute("tabindex", "-1");
            target.focus({ preventScroll: true });
        });
    });

    root.classList.add("dx-enhanced");
    toggle.hidden = false;

    resize();
    sync();
})();
