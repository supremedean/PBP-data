// Web push: encrypts a message for one phone (RFC 8291) and signs the request (RFC 8292) with standard web crypto. No packages needed.
const text = new TextEncoder(), P256 = { name: "ECDH", namedCurve: "P-256" }, SIGN = { name: "ECDSA", namedCurve: "P-256" };
export const b64 = bytes => btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
export const unb64 = s => Uint8Array.from(atob(String(s).replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
const join = (...parts) => { const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0)); let at = 0; for (const p of parts) { out.set(p, at); at += p.length; } return out; };

// The only places browsers hand out for push. Anything else in a subscription is refused.
const HOSTS = [/(^|\.)push\.apple\.com$/, /^fcm\.googleapis\.com$/, /(^|\.)push\.services\.mozilla\.com$/, /(^|\.)notify\.windows\.com$/];
export function validSub(sub) {
  try {
    const url = new URL(sub.endpoint);
    return url.protocol === "https:" && !url.port && HOSTS.some(h => h.test(url.hostname)) && unb64(sub.keys.p256dh).length === 65 && unb64(sub.keys.auth).length === 16;
  } catch { return false; }
}

export async function newKeys() {
  const pair = await crypto.subtle.generateKey(SIGN, true, ["sign", "verify"]);
  return { public: b64(await crypto.subtle.exportKey("raw", pair.publicKey)), private: await crypto.subtle.exportKey("jwk", pair.privateKey) };
}

async function hkdf(salt, secret, info, length) {
  const key = await crypto.subtle.importKey("raw", secret, "HKDF", false, ["deriveBits"]);
  return new Uint8Array(await crypto.subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt, info }, key, length * 8));
}

// `pair` and `salt` are only passed in by the test, which checks the example in RFC 8291.
export async function encrypt(sub, message, pair, salt = crypto.getRandomValues(new Uint8Array(16))) {
  const theirs = unb64(sub.keys.p256dh);
  pair ||= await crypto.subtle.generateKey(P256, true, ["deriveBits"]);
  const mine = new Uint8Array(await crypto.subtle.exportKey("raw", pair.publicKey));
  const shared = new Uint8Array(await crypto.subtle.deriveBits({ name: "ECDH", public: await crypto.subtle.importKey("raw", theirs, P256, false, []) }, pair.privateKey, 256));
  const secret = await hkdf(unb64(sub.keys.auth), shared, join(text.encode("WebPush: info\0"), theirs, mine), 32);
  const key = await crypto.subtle.importKey("raw", await hkdf(salt, secret, text.encode("Content-Encoding: aes128gcm\0"), 16), "AES-GCM", false, ["encrypt"]);
  const iv = await hkdf(salt, secret, text.encode("Content-Encoding: nonce\0"), 12);
  const body = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, join(text.encode(message), new Uint8Array([2]))));
  return join(salt, new Uint8Array([0, 0, 16, 0, mine.length]), mine, body);
}

const tokens = new Map(); // Apple asks senders to keep using one signature for at least an hour
async function signature(origin, keys, contact, now) {
  const old = tokens.get(origin + keys.public);
  if (old && old.until > now) return old.token;
  const part = x => b64(text.encode(JSON.stringify(x)));
  const head = `${part({ typ: "JWT", alg: "ES256" })}.${part({ aud: origin, exp: Math.floor(now / 1000) + 12 * 3600, sub: contact })}`;
  const key = await crypto.subtle.importKey("jwk", keys.private, SIGN, false, ["sign"]);
  const token = `${head}.${b64(await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, text.encode(head)))}`;
  tokens.set(origin + keys.public, { token, until: now + 6 * 3600000 });
  return token;
}

// Sends one message and returns the push service's answer as a status number. 201 is delivered to the service, 404 and 410 mean the phone is gone.
export async function sendPush(sub, message, { keys, contact, ttl, urgency = "high", now = Date.now() }) {
  const res = await fetch(sub.endpoint, {
    method: "POST", body: await encrypt(sub, JSON.stringify(message)), signal: AbortSignal.timeout(15000),
    headers: { TTL: String(Math.max(0, Math.round(ttl))), Urgency: urgency, "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", Authorization: `vapid t=${await signature(new URL(sub.endpoint).origin, keys, contact, now)}, k=${keys.public}` },
  });
  if (!res.ok) console.log("push refused", res.status, (await res.text()).slice(0, 200)); else await res.body?.cancel();
  return res.status;
}
