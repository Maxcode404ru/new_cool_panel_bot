import assert from "node:assert/strict";
import test from "node:test";
import { markdownExcerpt, markdownTitle, markdownToPlainText } from "./markdown-plain-text.ts";

test("markdownToPlainText removes supported syntax and preserves readable text", () => {
  const text = markdownToPlainText("# Заголовок\n\n**Важно:** [ссылка](https://example.com) и `код`.\n\n- пункт\n");
  assert.equal(text, "Заголовок Важно: ссылка и код. пункт");
});

test("markdownTitle uses the first non-empty line and bounds the result", () => {
  assert.equal(markdownTitle("# Первая строка\n\nВторая", "fallback"), "Первая строка");
  assert.equal(markdownTitle("", "fallback"), "fallback");
  assert.ok(markdownTitle("x".repeat(120), "fallback", 20).length <= 20);
});

test("markdownExcerpt returns a bounded fallback and excerpt", () => {
  assert.equal(markdownExcerpt("", "fallback"), "fallback");
  assert.equal(markdownExcerpt("**Короткий** текст", "fallback"), "Короткий текст");
  assert.ok(markdownExcerpt("x".repeat(220), "fallback", 40).endsWith("…"));
});
