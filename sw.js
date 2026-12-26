// Shows phone alerts and opens the right page when one is tapped. It only runs on phones that signed up on phone.html, and it keeps no
// copies of the site, so nobody ever sees an old page because of it.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));

self.addEventListener("push", e => {
  let m = {};
  try { m = e.data.json(); } catch {}
  // iPhones end the sign-up of a site that receives an alert without showing one, so something is always shown.
  e.waitUntil(self.registration.showNotification(m.title || "Play by Play", { body: m.body || "Open the site for the latest.", tag: m.tag || "note", icon: "phone/icon-192.png", badge: "phone/badge-96.png", data: { id: m.id || "", url: String(m.url || "") } }));
});

self.addEventListener("notificationclick", e => {
  e.notification.close();
  const { id, url } = e.notification.data || {};
  // The page reads its address only when it loads, so each tap gets a fresh one.
  const page = new URL(`index.html?from=${encodeURIComponent((id || "alert").slice(0, 8))}${/^#[\w/%.-]*$/.test(url) ? url : ""}`, self.registration.scope).href;
  const show = async () => {
    const open = (await self.clients.matchAll({ type: "window", includeUncontrolled: true }))[0];
    let there = null;
    if (open) try { there = await open.navigate(page); } catch {}
    if (there) await there.focus().catch(() => {}); else await self.clients.openWindow(page);
  };
  const count = async () => {
    if (!id) return;
    const sender = await (await caches.match("phone/sender"))?.text(); // phone.js put the address there
    if (sender) await fetch(sender + "/opened", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }), keepalive: true });
  };
  e.waitUntil(Promise.all([show(), count().catch(() => {})]));
});
