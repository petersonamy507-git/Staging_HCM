/**
 * The encrypted gateway (see backend/app/api/v1/endpoints/gateway.py): every call of the app is sent as one opaque `POST /api/v1/g`, so the browser's Network tab shows no
 * route, parameters or data. The developer login keeps plain calls. It is used in the production build, with VITE_GATEWAY=on, and in any build opened from another address than localhost. Where the browser offers
 * no WebCrypto (a plain http address that is not localhost) the call is not sent at all (`GatewayUnavailable`): the app never falls back to readable calls by itself.
 */
const BASE = '/api/v1'
const INFO = 'inoviohcm-gateway'
const encoder = new TextEncoder()
const decoder = new TextDecoder()

/** True on the developer's own computer (localhost): the one place the development build may keep readable calls and the inspector. Reached by any other address (a tunnel, a server) it behaves like production. */
export const ownMachine = () => ['localhost', '127.0.0.1', '[::1]', '::1'].includes(window.location.hostname)

/** Whether this page must send its calls through the gateway (the production build, VITE_GATEWAY=on, or any address other than the developer's own machine). */
export const gatewayWanted = () => !plainOrigin() && (import.meta.env.PROD || import.meta.env.VITE_GATEWAY === 'on' || !ownMachine())

/** TEMPORARY (remove when the test server has https): the origins named at build time in VITE_PLAIN_ORIGINS (comma-separated, e.g. http://54.234.242.199:8084) send readable calls,
 * because a plain http address offers no WebCrypto. Empty (the default) = no exception. The server must also run with GATEWAY_ONLY=false. */
export const plainOrigin = () => (import.meta.env.VITE_PLAIN_ORIGINS ?? '').split(',').map((origin: string) => origin.trim().replace(/\/$/, '')).filter(Boolean).includes(window.location.origin)

/** WebCrypto is only offered on https (and on localhost). */
export const gatewayAvailable = () => typeof crypto !== 'undefined' && Boolean(crypto.subtle)

/** Raised instead of sending a call in the clear when the gateway is wanted but the browser cannot encrypt: the app never falls back to readable calls on its own. */
export class GatewayUnavailable extends Error {
  constructor() { super('This page cannot make a secure connection. Open InovioHCM with its https:// address (or ask IT for it) and try again.') }
}

/** The sign-in token's role, read from its payload (the server checks it; this only decides plain or encrypted calls). */
export function roleOf(token: string | null): string {
  try {
    const payload = JSON.parse(atob((token ?? '').split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))) as { role?: string }
    return payload.role ?? ''
  } catch { return '' }
}

const toB64 = (data: ArrayBuffer | Uint8Array): string => {
  const bytes = data instanceof Uint8Array ? data : new Uint8Array(data)
  let text = ''
  for (let at = 0; at < bytes.length; at += 0x8000) text += String.fromCharCode(...bytes.subarray(at, at + 0x8000))
  return btoa(text)
}
const fromB64 = (text: string): Uint8Array<ArrayBuffer> => {
  const raw = atob(text)
  const bytes = new Uint8Array(new ArrayBuffer(raw.length))
  for (let at = 0; at < raw.length; at += 1) bytes[at] = raw.charCodeAt(at)
  return bytes
}

type Session = { key: CryptoKey; pub: string }
let session: Promise<Session> | null = null

/** One key per page load: a fresh ECDH key pair against the server's public key, turned into an AES-GCM key with HKDF. */
function agree(): Promise<Session> {
  if (!session) {
    session = (async () => {
      const served = await (await fetch(`${BASE}/g/key`)).json() as { key: string }
      const server = await crypto.subtle.importKey('raw', fromB64(served.key), { name: 'ECDH', namedCurve: 'P-256' }, false, [])
      const pair = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, false, ['deriveBits'])
      const bits = await crypto.subtle.deriveBits({ name: 'ECDH', public: server }, pair.privateKey, 256)
      const material = await crypto.subtle.importKey('raw', bits, 'HKDF', false, ['deriveKey'])
      const key = await crypto.subtle.deriveKey({ name: 'HKDF', hash: 'SHA-256', salt: new Uint8Array(0), info: encoder.encode(INFO) }, material, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt'])
      return { key, pub: toB64(await crypto.subtle.exportKey('raw', pair.publicKey)) }
    })()
    session.catch(() => { session = null })
  }
  return session
}

/** `fetch` for an /api/v1 address, sent through the gateway; the answer is a normal Response built from the decrypted reply. */
export async function gatewayFetch(url: string, init: { method?: string; headers?: Record<string, string>; body?: string | FormData } = {}): Promise<Response> {
  if (!gatewayAvailable()) throw new GatewayUnavailable()
  const path = url.slice(BASE.length)
  let upload: { name: string; type: string; data: string } | null = null
  let body: string | null = null
  if (init.body instanceof FormData) {
    const file = init.body.get('file')
    if (file instanceof File) upload = { name: file.name, type: file.type, data: toB64(await file.arrayBuffer()) }
  } else if (typeof init.body === 'string') body = init.body
  const plain = JSON.stringify({ m: init.method ?? 'GET', p: path, h: init.headers ?? {}, b: body, f: upload })
  for (let attempt = 0; ; attempt += 1) {
    const { key, pub } = await agree()
    const iv = crypto.getRandomValues(new Uint8Array(12))
    const sealed = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, encoder.encode(plain))
    const sent = await fetch(`${BASE}/g`, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ k: pub, n: toB64(iv), d: toB64(sealed) }) })
    if (sent.status === 400 && attempt === 0) { session = null; continue }  // the server's key changed (its secret was replaced): agree again once
    if (!sent.ok) return sent
    const reply = await sent.json() as { n: string; d: string }
    const opened = JSON.parse(decoder.decode(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: fromB64(reply.n) }, key, fromB64(reply.d)))) as { s: number; h: Record<string, string>; b: string }
    return new Response([101, 204, 205, 304].includes(opened.s) ? null : fromB64(opened.b), { status: opened.s, headers: opened.h })
  }
}
