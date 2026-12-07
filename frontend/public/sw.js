const CACHE_NAME = "talentpilot-v2";
const PRECACHE_ASSETS = [
    "/manifest.json",
    "/icon-192.png",
    "/icon-512.png",
];

self.addEventListener("install", (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => cache.addAll(PRECACHE_ASSETS))
    );
    self.skipWaiting();
});

self.addEventListener("activate", (event) => {
    event.waitUntil(
        caches.keys().then((keys) =>
            Promise.all(
                keys
                    .filter((key) => key !== CACHE_NAME)
                    .map((key) => caches.delete(key))
            )
        )
    );
    self.clients.claim();
});

function isStaticAsset(pathname) {
    return (
        PRECACHE_ASSETS.includes(pathname) ||
        pathname.startsWith("/_next/static/")
    );
}

self.addEventListener("fetch", (event) => {
    const { request } = event;
    if (request.method !== "GET") {
        return;
    }

    const url = new URL(request.url);
    if (url.protocol !== "http:" && url.protocol !== "https:") {
        return;
    }

    // Never intercept cross-origin requests (e.g. API calls) or authenticated requests.
    if (url.origin !== self.location.origin) {
        return;
    }
    if (request.headers.get("Authorization") || url.pathname.startsWith("/api/")) {
        return;
    }

    // Never intercept document navigations so HTML is always fetched fresh from the network.
    if (request.mode === "navigate") {
        return;
    }

    // Cache-First only for immutable Next.js static chunks and PWA icons/manifest.
    if (!isStaticAsset(url.pathname)) {
        return;
    }

    event.respondWith(
        caches.match(request).then((cached) => {
            if (cached) {
                return cached;
            }
            return fetch(request).then((response) => {
                if (!response || response.status !== 200 || response.type !== "basic") {
                    return response;
                }
                const responseClone = response.clone();
                caches.open(CACHE_NAME).then((cache) => {
                    cache.put(request, responseClone);
                });
                return response;
            });
        })
    );
});
