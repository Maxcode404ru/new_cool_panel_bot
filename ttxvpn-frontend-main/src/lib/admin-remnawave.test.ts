import assert from "node:assert/strict";
import test from "node:test";
import { remnawaveApiKeyRequired } from "./admin-remnawave.ts";

test("requires the API key when a stored key would move to a different URL", () => {
  assert.equal(remnawaveApiKeyRequired("https://old.example.com", "https://new.example.com", true), true);
  assert.equal(remnawaveApiKeyRequired(null, "https://new.example.com", true), true);
});

test("does not require the API key for an unchanged, cleared or keyless URL", () => {
  assert.equal(remnawaveApiKeyRequired("https://old.example.com", " https://old.example.com ", true), false);
  assert.equal(remnawaveApiKeyRequired("https://old.example.com", "", true), false);
  assert.equal(remnawaveApiKeyRequired("https://old.example.com", "https://new.example.com", false), false);
});
