import { test } from "node:test";
import assert from "node:assert/strict";
import { SignJWT } from "jose";

process.env.JWT_SECRET = "test-secret-do-not-use-in-production";
const { verifySession } = await import("./session.ts");

const secretKey = new TextEncoder().encode(process.env.JWT_SECRET);

function sign(payload: Record<string, unknown>): Promise<string> {
  return new SignJWT(payload)
    .setProtectedHeader({ alg: "HS256" })
    .setExpirationTime("1h")
    .sign(secretKey);
}

test("verifySession: new-shape token keeps its permissions array as-is", async () => {
  const token = await sign({ sub: "42", permissions: ["admin.support"] });
  const session = await verifySession(token);
  assert.deepEqual(session?.permissions, ["admin.support"]);
});

test("verifySession: preserves the signed Telegram MiniApp context", async () => {
  const token = await sign({ sub: "42", permissions: [], client_context: "telegram_mini_app" });
  const session = await verifySession(token);
  assert.equal(session?.client_context, "telegram_mini_app");
});

test("verifySession: legacy is_admin:true bridges to superadmin wildcard", async () => {
  const token = await sign({ sub: "42", is_admin: true });
  const session = await verifySession(token);
  assert.deepEqual(session?.permissions, ["*"]);
});

test("verifySession: legacy is_admin:false bridges to no permissions", async () => {
  const token = await sign({ sub: "42", is_admin: false });
  const session = await verifySession(token);
  assert.deepEqual(session?.permissions, []);
});

test("verifySession: payload with neither shape is rejected", async () => {
  const token = await sign({ sub: "42" });
  assert.equal(await verifySession(token), null);
});

test("verifySession: missing sub is rejected even with valid permissions", async () => {
  const token = await sign({ permissions: ["*"] });
  assert.equal(await verifySession(token), null);
});

test("verifySession: tampered signature is rejected", async () => {
  const token = await sign({ sub: "42", permissions: ["*"] });
  const [header, payload, signature] = token.split(".");
  const tamperedSignature = (signature[0] === "a" ? "b" : "a") + signature.slice(1);
  assert.equal(await verifySession(`${header}.${payload}.${tamperedSignature}`), null);
});
