import test from "node:test";
import assert from "node:assert/strict";
import { filterVisibleInformationTabs, parseInformationTab, resolveInformationDocumentSlug } from "./information-tabs.ts";

test("filterVisibleInformationTabs hides disabled sections and keeps missing flags visible", () => {
  const tabs = [
    { key: "news" as const, label: "News" },
    { key: "faq" as const, label: "FAQ" },
    { key: "documents" as const, label: "Documents" },
  ];

  assert.deepEqual(
    filterVisibleInformationTabs(tabs, { news: false, documents: false }).map((tab) => tab.key),
    ["faq"],
  );
  assert.deepEqual(filterVisibleInformationTabs(tabs, null).map((tab) => tab.key), ["news", "faq", "documents"]);
});

test("parseInformationTab accepts supported tab names", () => {
  assert.equal(parseInformationTab("news"), "news");
  assert.equal(parseInformationTab("faq"), "faq");
  assert.equal(parseInformationTab("documents"), "documents");
});

test("parseInformationTab falls back to news for missing or unknown values", () => {
  assert.equal(parseInformationTab(undefined), "news");
  assert.equal(parseInformationTab(null), "news");
  assert.equal(parseInformationTab("settings"), "news");
});

test("resolveInformationDocumentSlug selects a requested document or the first one", () => {
  const documents = [{ slug: "terms" }, { slug: "privacy" }];
  assert.equal(resolveInformationDocumentSlug("privacy", documents), "privacy");
  assert.equal(resolveInformationDocumentSlug("missing", documents), "terms");
  assert.equal(resolveInformationDocumentSlug(undefined, documents), "terms");
  assert.equal(resolveInformationDocumentSlug("terms", []), null);
});
