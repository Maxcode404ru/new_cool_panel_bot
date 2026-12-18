import assert from "node:assert/strict";
import test from "node:test";
import { isLegalDocumentSlug, publicDocumentPath } from "./public-documents.ts";

test("legal documents use dedicated indexable paths", () => {
  assert.equal(isLegalDocumentSlug("terms"), true);
  assert.equal(isLegalDocumentSlug("privacy"), true);
  assert.equal(isLegalDocumentSlug("other"), false);
  assert.equal(publicDocumentPath("terms"), "/terms");
  assert.equal(publicDocumentPath("privacy"), "/privacy");
});

test("other documents keep their encoded documents path", () => {
  assert.equal(publicDocumentPath("refund rules"), "/documents/refund%20rules");
});
