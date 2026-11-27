import assert from "node:assert/strict";
import test from "node:test";
import {
  GENERAL_SETTINGS_SECTIONS,
  parseGeneralSettingsSection,
} from "./admin-settings-sections.ts";

test("general settings always fall back to the first section", () => {
  assert.equal(GENERAL_SETTINGS_SECTIONS[0], "branding");
  assert.equal(parseGeneralSettingsSection(undefined), "branding");
  assert.equal(parseGeneralSettingsSection(null), "branding");
  assert.equal(parseGeneralSettingsSection(""), "branding");
  assert.equal(parseGeneralSettingsSection("unknown"), "branding");
});

test("general settings accept every known section", () => {
  for (const section of GENERAL_SETTINGS_SECTIONS) {
    assert.equal(parseGeneralSettingsSection(section), section);
  }
});
