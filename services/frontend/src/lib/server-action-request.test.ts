import assert from "node:assert/strict";
import test from "node:test";
import { isPageFormPost, isServerActionRequest } from "./server-action-request.ts";

test("detects a POST request carrying the Next Server Action marker", () => {
  const request = new Request("https://example.test/login", {
    method: "POST",
    headers: { "Next-Action": "x" },
  });

  assert.equal(isServerActionRequest(request), true);
});

test("does not classify ordinary POSTs or non-POST requests as Server Actions", () => {
  const ordinaryPost = new Request("https://example.test/api/auth/logout", { method: "POST" });
  const markedGet = new Request("https://example.test/login", {
    headers: { "Next-Action": "x" },
  });

  assert.equal(isServerActionRequest(ordinaryPost), false);
  assert.equal(isServerActionRequest(markedGet), false);
});

test("detects page urlencoded and multipart POSTs that Next.js routes to the action handler", () => {
  const urlencoded = new Request("https://example.test/login", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
  });
  const multipart = new Request("https://example.test/", {
    method: "POST",
    headers: { "Content-Type": "multipart/form-data; boundary=test" },
  });
  const parameterized = new Request("https://example.test/pricing", {
    method: "POST",
    headers: { "Content-Type": "Application/X-WWW-Form-Urlencoded; charset=UTF-8" },
  });

  assert.equal(isPageFormPost(urlencoded, "/login"), true);
  assert.equal(isPageFormPost(multipart, "/"), true);
  assert.equal(isPageFormPost(parameterized, "/pricing"), true);
});

test("allows API form POSTs and ignores non-form or non-POST page requests", () => {
  const apiForm = new Request("https://example.test/api/auth/logout", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
  });
  const apiUpload = new Request("https://example.test/api/cabinet/admin/migrations/bedolaga/upload", {
    method: "POST",
    headers: { "Content-Type": "multipart/form-data; boundary=test" },
  });
  const pageLikeApi = new Request("https://example.test/api-docs", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
  });
  const uppercaseMultipart = new Request("https://example.test/login", {
    method: "POST",
    headers: { "Content-Type": "Multipart/Form-Data; boundary=test" },
  });
  const jsonPagePost = new Request("https://example.test/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  const formGet = new Request("https://example.test/login", {
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
  });
  const missingContentType = new Request("https://example.test/login", { method: "POST" });

  assert.equal(isPageFormPost(apiForm, "/api/auth/logout"), false);
  assert.equal(isPageFormPost(apiUpload, "/api/cabinet/admin/migrations/bedolaga/upload"), false);
  assert.equal(isPageFormPost(apiForm, "/api"), false);
  assert.equal(isPageFormPost(pageLikeApi, "/api-docs"), true);
  assert.equal(isPageFormPost(uppercaseMultipart, "/login"), true);
  assert.equal(isPageFormPost(jsonPagePost, "/login"), false);
  assert.equal(isPageFormPost(formGet, "/login"), false);
  assert.equal(isPageFormPost(missingContentType, "/login"), false);
});
