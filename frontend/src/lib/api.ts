/**
 * Talking to the server.
 *
 * Everyone is signed in from the first tap: a new visitor is given a guest
 * account quietly, and its token is kept on the device. Signing up later turns
 * that guest into a full account, so nothing done before is lost.
 *
 * On the website the API is on the same address as the pages. In the phone app
 * the pages live inside the app, so VITE_API_URL names the server.
 */

import type { AccountRequest, Order, User } from "./types";

const BASE = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "");
const TOKEN_KEY = "exam.token";
const ADMIN_KEY = "exam.admin";
const AFTER_PAYING_KEY = "exam.afterPaying";
const OFFLINE = "No connection. Check your internet and try again.";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function stored(key: string, where: Storage | undefined): string | null {
  try {
    return where?.getItem(key) ?? null;
  } catch {
    return null; // private windows may refuse storage; the app still works for the visit
  }
}

function keep(key: string, value: string | null, where: Storage | undefined): void {
  try {
    if (value === null) where?.removeItem(key);
    else where?.setItem(key, value);
  } catch {
    /* see stored() */
  }
}

let token = stored(TOKEN_KEY, globalThis.localStorage);
let makingGuest: Promise<string> | null = null;

function setToken(value: string | null): void {
  token = value;
  keep(TOKEN_KEY, value, globalThis.localStorage);
}

async function send<T>(method: string, path: string, body: unknown, headers: Record<string, string>): Promise<T> {
  let response: Response;
  try {
    response = await fetch(BASE + path, {
      method,
      headers: body === undefined ? headers : { ...headers, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, OFFLINE);
  }
  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    /* an empty or broken answer: handled by the status below */
  }
  if (!response.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    throw new ApiError(response.status, typeof detail === "string" ? detail : "Something went wrong. Try again.");
  }
  return data as T;
}

function ensureToken(): Promise<string> {
  if (token) return Promise.resolve(token);
  makingGuest ??= send<{ token: string }>("POST", "/api/auth/guest", undefined, {})
    .then((made) => {
      setToken(made.token);
      return made.token;
    })
    .finally(() => {
      makingGuest = null;
    });
  return makingGuest;
}

/** A call as the person using the app. A token that has stopped working is replaced by a new guest once. */
export async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  const first = await ensureToken();
  try {
    return await send<T>(method, path, body, { Authorization: `Bearer ${first}` });
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401 || path.startsWith("/api/auth/")) throw error;
    if (token === first) setToken(null);
    const fresh = await ensureToken();
    return send<T>(method, path, body, { Authorization: `Bearer ${fresh}` });
  }
}

export const get = <T,>(path: string) => api<T>("GET", path);

type Signed = { token: string; user: User };
type Asked = { pending: true; request: AccountRequest };

/** Signs up. Where the admin approves new accounts there is no account yet, and the
 * request that was filed comes back instead: the person stays a guest until it is approved. */
export async function signUp(name: string, email: string, password: string): Promise<{ user: User } | { asked: AccountRequest }> {
  const answer = await api<Signed | Asked>("POST", "/api/auth/signup", { name, email, password });
  if ("pending" in answer) return { asked: answer.request };
  setToken(answer.token);
  return { user: answer.user };
}

export async function logIn(email: string, password: string): Promise<User> {
  const signed = await api<Signed>("POST", "/api/auth/login", { email, password });
  setToken(signed.token);
  return signed.user;
}

export async function logOut(): Promise<void> {
  try {
    await api("POST", "/api/auth/logout");
  } finally {
    setToken(null); // the next call starts a new guest
  }
}

/** Saves a running test's answer sheet as the page is being closed, when an ordinary call would be cut off. */
export function saveSheetOnLeave(attemptId: number, sheet: { answers: Record<string, number>; marked: number[] }): void {
  if (!token) return;
  void fetch(`${BASE}/api/attempts/${attemptId}/answers`, {
    method: "PUT",
    keepalive: true,
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify(sheet),
  }).catch(() => undefined);
}

// ---------------------------------------------------------------- paying for tests

/** Opens a payment for `tests` tests and sends the person to the gateway. `backTo` is the
 * page to offer once the payment is confirmed. Does not return unless something fails. */
export async function buyTests(tests: number, provider: string, backTo: string): Promise<void> {
  const order = await api<Order>("POST", "/api/billing/checkout", { tests, provider });
  keep(AFTER_PAYING_KEY, backTo, globalThis.sessionStorage);
  if (order.pay.fields) {
    // Some gateways want a form posted to them rather than a link followed.
    const form = document.createElement("form");
    form.method = "POST";
    form.action = order.pay.url;
    for (const [name, value] of Object.entries(order.pay.fields)) {
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = name;
      input.value = value;
      form.append(input);
    }
    document.body.append(form);
    form.submit();
  } else {
    window.location.assign(order.pay.url);
  }
  await new Promise(() => undefined); // the page is leaving
}

/** The page to go back to after paying, if one was noted. Read once. */
export function takeAfterPaying(): string | null {
  const path = stored(AFTER_PAYING_KEY, globalThis.sessionStorage);
  return path && path.startsWith("/") && !path.startsWith("//") ? path : null;
}

// ---------------------------------------------------------------- the admin page

export function adminSignedIn(): boolean {
  return stored(ADMIN_KEY, globalThis.sessionStorage) !== null;
}

export async function adminLogIn(username: string, password: string): Promise<void> {
  const made = await send<{ token: string }>("POST", "/api/admin/login", { username, password }, {});
  keep(ADMIN_KEY, made.token, globalThis.sessionStorage);
}

export function adminLogOut(): void {
  keep(ADMIN_KEY, null, globalThis.sessionStorage);
}

export async function admin<T>(method: string, path: string, body?: unknown): Promise<T> {
  const pass = stored(ADMIN_KEY, globalThis.sessionStorage) ?? "";
  try {
    return await send<T>(method, `/api/admin${path}`, body, { "X-Admin-Token": pass });
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) adminLogOut();
    throw error;
  }
}

export const adminStatus = () => send<{ enabled: boolean; username: boolean }>("GET", "/api/admin/status", undefined, {});

export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong. Try again.";
}
