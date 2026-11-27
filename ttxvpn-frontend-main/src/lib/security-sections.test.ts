import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_SECURITY_SECTION,
  SECURITY_SECTIONS,
  parseSecuritySection,
  securityHref,
} from "./security-sections.ts";

test("security defaults to anti-sharing for missing or unknown sections", () => {
  assert.equal(DEFAULT_SECURITY_SECTION, "anti-sharing");
  assert.equal(parseSecuritySection(undefined), "anti-sharing");
  assert.equal(parseSecuritySection(null), "anti-sharing");
  assert.equal(parseSecuritySection(""), "anti-sharing");
  assert.equal(parseSecuritySection("unknown"), "anti-sharing");
});

test("security accepts every known section and keeps it in links", () => {
  for (const section of SECURITY_SECTIONS) {
    assert.equal(parseSecuritySection(section), section);
    assert.equal(securityHref(section), `/admin/security?section=${section}`);
  }
});
