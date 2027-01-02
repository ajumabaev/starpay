self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

// Chrome shows the install popup only when the worker has a fetch handler.
// This handler does not intercept, so pages and streams stay on the network.
self.addEventListener("fetch", () => {});
