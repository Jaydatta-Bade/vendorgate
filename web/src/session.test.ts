import { describe, expect, it } from "vitest";

import { readIdentity } from "./session";

function token(claims: object): string {
  const part = (value: object) => btoa(JSON.stringify(value)).replace(/=+$/, "").replace(/\+/g, "-").replace(/\//g, "_");
  return `${part({ alg: "RS256" })}.${part(claims)}.signature`;
}

describe("readIdentity", () => {
  it("reads the subject, roles and expiry from a token's claims", () => {
    const identity = readIdentity(token({ sub: "lena@halden.example", roles: ["approver"], exp: 1_900_000_000 }));

    expect(identity?.sub).toBe("lena@halden.example");
    expect(identity?.roles).toEqual(["approver"]);
    expect(identity?.expiresAt.getTime()).toBe(1_900_000_000_000);
  });

  it("treats a token without roles as having none", () => {
    expect(readIdentity(token({ sub: "x", exp: 1 }))?.roles).toEqual([]);
  });

  it.each([["not a token"], ["a.b.c"], [token({ roles: [] })], [token({ sub: "x" })]])(
    "refuses %s",
    (value) => {
      expect(readIdentity(value)).toBeNull();
    },
  );
});
