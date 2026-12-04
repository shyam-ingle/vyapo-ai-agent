// Service Worker for Vyapo Admin PWA
const CACHE_NAME = 'vyapo-admin-v3';
const STATIC_ASSETS = [
    '/admin/',
    '/admin/index.html',
];

// Install: cache static assets
self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS))
    );
    self.skipWaiting();
});

// Activate: clean up old caches
self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys().then((keys) =>
            Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
        )
    );
    self.clients.claim();
});

// Fetch: network first, fallback to cache (keeps admin data fresh)
self.addEventListener('fetch', (event) => {
    const url = new URL(event.request.url);
    if (url.protocol !== 'http:' && url.protocol !== 'https:') {
        return;
    }

    // Only cache GET static assets; never cache API/data calls
    if (event.request.method !== 'GET') return;
    if (url.origin !== self.location.origin) return;
    if (url.pathname.endsWith('/chats') ||
        url.pathname.includes('/campaign/') ||
        url.pathname.startsWith('/chat/') ||
        url.search.includes('refresh=')) {
        return;
    }

    // Always go to network for API calls
    if (url.pathname.startsWith('/admin/chats') ||
        url.pathname.startsWith('/admin/chat') ||
        url.pathname.startsWith('/admin/send') ||
        url.pathname.startsWith('/admin/pause') ||
        url.pathname.startsWith('/admin/master/') ||
        url.pathname.startsWith('/admin/notifications/')) {
        return; // Let it pass through to network
    }

    // For static assets, try network then fall back to cache
    event.respondWith(
        fetch(event.request)
            .then((response) => {
                const clone = response.clone();
                caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone)).catch(() => {});
                return response;
            })
            .catch(() => caches.match(event.request))
    );
});

self.addEventListener('push', (event) => {
    let payload = {};
    try {
        payload = event.data ? event.data.json() : {};
    } catch (e) {
        payload = {};
    }

    const title = payload.title || 'Vyapo Admin';
    const options = {
        body: payload.body || 'New update',
        icon: payload.icon || '/admin/icon-192.png',
        badge: payload.badge || '/admin/icon-192.png',
        tag: payload.tag || 'vyapo-admin',
        renotify: !!payload.renotify,
        data: payload.data || {},
    };

    event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', (event) => {
    event.notification.close();
    const data = event.notification.data || {};
    const params = new URLSearchParams();
    if (data.hotel_id) params.set('notif_hotel_id', data.hotel_id);
    if (data.session_id) params.set('notif_session_id', data.session_id);
    if (data.event_type) params.set('notif_event_type', data.event_type);
    const targetUrl = `/admin/${params.toString() ? `?${params.toString()}` : ''}`;

    event.waitUntil((async () => {
        const clientsList = await clients.matchAll({ type: 'window', includeUncontrolled: true });
        for (const client of clientsList) {
            if (client.url.includes('/admin')) {
                await client.focus();
                try {
                    await client.navigate(targetUrl);
                } catch (e) {
                    // ignore and continue
                }
                return;
            }
        }
        await clients.openWindow(targetUrl);
    })());
});
