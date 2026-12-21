// Service worker: shows push notifications and opens the digest when one is tapped.
// It has no fetch handler, so pages always come from the network.
self.addEventListener('push', event => {
    let message = {};
    try {
        message = event.data.json();
    } catch (error) {
        console.error('Unreadable push message:', error);
    }
    // iOS requires every push to show a notification, so fall back to a plain one.
    event.waitUntil(self.registration.showNotification(message.title || 'Capsule digest', {
        body: message.body || 'Your highlights are ready.',
        icon: '/static/icons/icon-192.png',
        data: { url: message.url || '/digest/today' },
    }));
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
