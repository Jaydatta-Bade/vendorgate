import type { Role } from "./types";

// The token lives for this tab only (sessionStorage) and never goes into a
// URL. The claims are decoded for display; the API verifies the signature.

const KEY = "vendorgate.token";

export interface Identity {
  token: string;
  sub: string;
  roles: Role[];
  expiresAt: Date;
}

export function readIdentity(token: string): Identity | null {
  const part = token.trim().split(".")[1];
  if (!part) return null;
  try {
    const json = atob(part.replace(/-/g, "+").replace(/_/g, "/"));
    const claims = JSON.parse(json) as { sub?: unknown; roles?: unknown; exp?: unknown };
    if (typeof claims.sub !== "string" || typeof claims.exp !== "number") return null;
    const roles = Array.isArray(claims.roles) ? (claims.roles as Role[]) : [];
    return { token: token.trim(), sub: claims.sub, roles, expiresAt: new Date(claims.exp * 1000) };
  } catch {
    return null;
  }
}

export function loadIdentity(): Identity | null {
  let stored: string | null = null;
  try {
    stored = sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
  const identity = stored ? readIdentity(stored) : null;
  return identity && identity.expiresAt > new Date() ? identity : null;
}

export function saveIdentity(identity: Identity | null): void {
  try {
    if (identity) sessionStorage.setItem(KEY, identity.token);
    else sessionStorage.removeItem(KEY);
  } catch {
    // Storage blocked: the identity still lasts until the page reloads.
  }
}
