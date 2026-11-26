(() => {
    "use strict";

    if (window.DecodeChatSession) {
        return;
    }

    function create() {
        const lifecycle = window.DecodeChatLifecycle;

        const signal = lifecycle?.signal();

        function isActive() {
            return !signal || !signal.aborted;
        }

        function listen(
            target,
            event,
            callback,
            options
        ) {
            if (!target || !isActive()) {
                return;
            }

            if (!signal) {
                target.addEventListener(
                    event,
                    callback,
                    options
                );

                return;
            }

            const settings = typeof options === "boolean"
                ? { capture: options }
                : { ...(options || {}) };

            settings.signal = signal;

            target.addEventListener(
                event,
                callback,
                settings
            );
        }

        function observe(observer, target, options) {
            if (!isActive()) {
                observer.disconnect();
                return;
            }

            observer.observe(target, options);

            if (signal) {
                lifecycle.register(() => {
                    observer.disconnect();
                });
            }
        }

        function guard(callback) {
            return function (...args) {
                if (!isActive()) {
                    return;
                }

                return callback.apply(this, args);
            };
        }

        function cleanup(callback) {
            if (signal && isActive()) {
                return lifecycle.register(callback);
            }

            return false;
        }

        return Object.freeze({
            signal,
            isActive,
            listen,
            observe,
            guard,
            cleanup
        });
    }

    window.DecodeChatSession = Object.freeze({
        create
    });
})();
