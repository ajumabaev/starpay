document.addEventListener('DOMContentLoaded', function () {
    const configEl = document.getElementById('ton-poll-config');
    if (!configEl) return;

    const pollUrl = configEl.dataset.pollUrl;
    const doneRedirectUrl = configEl.dataset.redirectUrl;
    const intervalMs = parseInt(configEl.dataset.interval || '3000', 10);
    let stopped = false;

    console.log('TON status polling started...', { pollUrl, intervalMs });

    async function pollTonStatus() {
        if (stopped) return;

        try {
            const response = await fetch(pollUrl, {
                credentials: 'same-origin',
                headers: {
                    'X-Requested-With': 'XMLHttpRequest'
                }
            });

            if (response.ok) {
                const contentType = response.headers.get('content-type');
                if (contentType && contentType.includes('application/json')) {
                    const data = await response.json();
                    if (data.ready) {
                        stopped = true;
                        console.log('TON Token Ready! Redirecting...');
                        window.location.assign(doneRedirectUrl);
                        return;
                    }
                } else {
                    console.error('Expected JSON but received:', contentType);
                    // If we get HTML (likely login page), stop polling to avoid clutter
                    if (contentType && contentType.includes('text/html')) {
                        console.warn('Authentication might have expired or URL is redirected. Stopping poll.');
                        stopped = true;
                    }
                }
            } else {
                console.error('Polling request failed with status:', response.status);
            }
        } catch (error) {
            console.error('Polling error:', error);
        }

        if (!stopped) {
            window.setTimeout(pollTonStatus, intervalMs);
        }
    }

    window.setTimeout(pollTonStatus, intervalMs);
});
