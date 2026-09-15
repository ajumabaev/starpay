(function () {
    "use strict";

    const STORAGE_KEY = "starpay:admin:tz";
    const FAIL_KEY = "starpay:admin:tz:fail_at";
    const FAIL_COOLDOWN_MS = 5 * 60 * 1000;

    function browserTimezone() {
        try {
            return Intl.DateTimeFormat().resolvedOptions().timeZone || "";
        } catch (_error) {
            return "";
        }
    }

    function readStorage(key) {
        try {
            return sessionStorage.getItem(key) || "";
        } catch (_error) {
            return "";
        }
    }

    function writeStorage(key, value) {
        try {
            sessionStorage.setItem(key, value);
        } catch (_error) {
            /* private mode / quota */
        }
    }

    function csrfToken() {
        return document.cookie
            .split(";")
            .map((part) => part.trim())
            .find((part) => part.startsWith("csrftoken="))
            ?.split("=")[1];
    }

    function syncTimezone() {
        const detectUrl = document.body?.dataset?.StarPayTimezoneDetectUrl;
        if (!detectUrl) {
            return;
        }

        const tz = browserTimezone();
        if (!tz) {
            return;
        }

        const profileTz = (document.body.dataset.StarPayProfileTimezone || "").trim();
        if (profileTz === tz) {
            writeStorage(STORAGE_KEY, tz);
            return;
        }

        // Already pushed this browser TZ in this tab — wait for next full render
        // (avoids POST spam when Preferences still shows the old value).
        if (readStorage(STORAGE_KEY) === tz) {
            return;
        }

        const failedAt = Number(readStorage(FAIL_KEY) || "0");
        if (failedAt && Date.now() - failedAt < FAIL_COOLDOWN_MS) {
            return;
        }

        fetch(detectUrl, {
            method: "POST",
            credentials: "same-origin",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": csrfToken() || "",
            },
            body: JSON.stringify({ timezone: tz }),
        })
            .then((response) => {
                if (!response.ok) {
                    throw new Error("timezone_detect_failed");
                }
                return response.json().catch(() => ({ ok: true, timezone: tz, updated: true }));
            })
            .then((data) => {
                const saved = (data && data.timezone) || tz;
                writeStorage(STORAGE_KEY, saved);
                document.body.dataset.StarPayProfileTimezone = saved;
                // One soft reload only when the persisted profile TZ actually changed.
                if (data && data.updated && profileTz !== saved) {
                    window.location.reload();
                }
            })
            .catch(() => {
                writeStorage(FAIL_KEY, String(Date.now()));
            });
    }

    function boot() {
        syncTimezone();
        document.addEventListener("visibilitychange", () => {
            if (document.visibilityState === "visible") {
                syncTimezone();
            }
        });
    }

    // Unfold loads this script in <head> — body/dataset exist only after parse.
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", boot);
    } else {
        boot();
    }
})();
