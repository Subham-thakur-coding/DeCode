(() => {
    "use strict";

    if (window.DecodeChatLifecycle) {
        return;
    }

    let activeSession = null;

    function begin() {
        if (activeSession !== null) {
            throw new Error(
                "A chat session is already active."
            );
        }

        const controller = new AbortController();

        const session = {
            controller,
            cleanups: [],
            disposed: false
        };

        activeSession = session;

        return controller.signal;
    }

    function register(cleanup) {
        if (typeof cleanup !== "function") {
            throw new TypeError(
                "Chat cleanup must be a function."
            );
        }

        if (!activeSession || activeSession.disposed) {
            return false;
        }

        activeSession.cleanups.push(cleanup);

        return true;
    }

    function dispose() {
        const session = activeSession;

        if (!session || session.disposed) {
            return;
        }

        session.disposed = true;
        activeSession = null;

        session.controller.abort();

        for (const cleanup of session.cleanups.reverse()) {
            try {
                cleanup();
            } catch {
                console.warn(
                    "A chat cleanup operation failed."
                );
            }
        }

        session.cleanups.length = 0;
    }

    function signal() {
        return activeSession
            ? activeSession.controller.signal
            : undefined;
    }

    window.DecodeChatLifecycle = Object.freeze({
        begin,
        register,
        dispose,
        signal
    });

    window.addEventListener(
        "pagehide",
        dispose
    );
})();
