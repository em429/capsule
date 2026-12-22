// Service worker: shows push notifications, opens the digest when one is tapped, and keeps
// a copy of the latest digest so that it opens without a connection. Pages always come from
// the network when there is one. Without it, the copy answers digest addresses and the front
// page (where the home-screen icon opens).
const CACHE = 'capsule-offline';
// Where the saved digest page is stored. Not a real route.
const SAVED_DIGEST = '/offline/digest';
// What the digest page loads. Add to this when the page starts loading something else.
const ASSETS = [
    '/static/css/output.css',
    '/static/js/script.js',
    '/static/images/doggo.webp',
    '/static/icons/icon-192.png',
];
const DIGEST_PATH = /^\/digest\/(today|\d{4}-\d{2}-\d{2})$/;

// Saves a digest page, unless it is of an older day than the one already saved.
async function keepDigest(response) {
    // Set by the server on digest pages only, so a login or error page is never saved.
    const day = response.headers.get('X-Digest-Day');
    if (!response.ok || response.redirected || !day) return;
    const cache = await caches.open(CACHE);
    const saved = await cache.match(SAVED_DIGEST);
    if (saved && saved.headers.get('X-Digest-Day') > day) return;
    await cache.addAll(ASSETS);
    await cache.put(SAVED_DIGEST, response);
}

// Fetches a digest page only to save it. Failing is not an error: there may be no connection.
async function saveDigest(url) {
    try {
        await keepDigest(await fetch(url));
    } catch (error) {
        console.warn('Could not save the digest:', error);
    }
}

async function digestPage(event, day) {
    try {
        const response = await fetch(event.request);
        event.waitUntil(keepDigest(response.clone())
            .catch(error => console.warn('Could not save the digest:', error)));
        return response;
    } catch (error) {
        const saved = await caches.match(SAVED_DIGEST);
        // The saved copy stands in for its own day or a later one (the notification's, say),
        // not for an older day, which is a different digest.
        if (saved && (day === 'today' || day >= saved.headers.get('X-Digest-Day'))) return saved;
        throw error;
    }
}

// The front page is random picks, which are never saved, so offline it is the saved digest,
// with the page's hidden line about being offline shown.
async function frontPage(request) {
    try {
        return await fetch(request);
    } catch (error) {
        const saved = await caches.match(SAVED_DIGEST);
        if (!saved) throw error;
        const html = await saved.text();
        return new Response(html.replace('<p data-offline-note hidden', '<p data-offline-note'),
            { headers: saved.headers });
    }
}

self.addEventListener('install', event => {
    self.skipWaiting();
    event.waitUntil(saveDigest('/digest/today'));
});

self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));

self.addEventListener('fetch', event => {
    const url = new URL(event.request.url);
    if (url.origin !== self.location.origin) return;
    // Logging out takes the saved highlights off the device too. The request goes on as usual.
    if (event.request.method === 'POST' && url.pathname === '/logout') {
        event.waitUntil(caches.delete(CACHE));
    }
    if (event.request.method !== 'GET') return;
    const digest = url.pathname.match(DIGEST_PATH);
    if (digest && event.request.mode === 'navigate') {
        event.respondWith(digestPage(event, digest[1]));
    } else if (url.pathname === '/' && event.request.mode === 'navigate') {
        event.respondWith(frontPage(event.request));
    } else if (ASSETS.includes(url.pathname)) {
        event.respondWith(fetch(event.request)
            .catch(async () => (await caches.match(url.pathname)) || Response.error()));
    }
});

self.addEventListener('push', event => {
    let message = {};
    try {
        message = event.data.json();
    } catch (error) {
        console.error('Unreadable push message:', error);
    }
    const url = message.url || '/digest/today';
    // iOS requires every push to show a notification, so fall back to a plain one.
    // The digest is saved now, while there is a connection: it may be gone by the tap.
    event.waitUntil(Promise.all([
        self.registration.showNotification(message.title || 'Capsule digest', {
            body: message.body || 'Your highlights are ready.',
            icon: '/static/icons/icon-192.png',
            data: { url },
        }),
        saveDigest(url),
    ]));
});

self.addEventListener('notificationclick', event => {
    event.notification.close();
    const url = new URL(event.notification.data.url, self.location.origin).href;
    event.waitUntil((async () => {
        const [open] = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
        if (open) {
            try {
                await open.focus();
                await open.navigate(url);
                return;
            } catch (error) {
                console.error('Could not reuse the open window:', error);
            }
        }
        await self.clients.openWindow(url);
    })());
});
