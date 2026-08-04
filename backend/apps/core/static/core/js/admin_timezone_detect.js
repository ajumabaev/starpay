(function () {
    "use strict";

    const detectUrl = document.body?.dataset?.StarPayTimezoneDetectUrl;
    if (!detectUrl) {
        return;
    }

    let browserTimezone = "";
    try {
        browserTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
    } catch (_error) {
        return;
    }
    if (!browserTimezone) {
        return;
    }

    const profileTz = (document.body.dataset.StarPayProfileTimezone || "").trim();
    if (profileTz && profileTz === browserTimezone) {
        return;
    }

    const csrfToken = document.cookie
        .split(";")
        .map((part) => part.trim())
        .find((part) => part.startsWith("csrftoken="))
        ?.split("=")[1];

    fetch(detectUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken || "",
        },
        body: JSON.stringify({ timezone: browserTimezone }),
    })
        .then((response) => {
            if (!response.ok) {
                throw new Error("timezone_detect_failed");
            }
            if (!profileTz || profileTz !== browserTimezone) {
                window.location.reload();
            }
        })
        .catch(() => {});
})();
