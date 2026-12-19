import assert from "node:assert/strict";
import test from "node:test";
import { campaignErrorKey, safeCampaignDetail } from "./campaign-errors.ts";

test("a campaign label conflict maps to the unavailable-link message", () => {
  assert.equal(campaignErrorKey("campaign_label_conflict"), "duplicate_label_error");
});

test("campaign validation keeps the generic validation message", () => {
  for (const code of ["campaign_name_invalid", "campaign_bonus_invalid", "campaign_label_invalid", "invalid_campaign_label"]) {
    assert.equal(campaignErrorKey(code), "validation_error");
  }
  assert.equal(campaignErrorKey("campaign_not_found"), "not_found_error");
});

test("unknown campaign errors stay with the caller fallback", () => {
  for (const code of ["", null, undefined, "campaign_label_immutable", "invalid_body", 42]) {
    assert.equal(campaignErrorKey(code), null);
  }
});

test("only safe campaign details pass through the proxy", () => {
  assert.equal(safeCampaignDetail("campaign_label_conflict"), "campaign_label_conflict");
  assert.equal(safeCampaignDetail("invalid_campaign_label"), "invalid_campaign_label");
  for (const value of ["internal_error", "campaign-label", "", null, 42, { detail: "campaign_label_conflict" }]) {
    assert.equal(safeCampaignDetail(value), undefined);
  }
});

test("FastAPI validation arrays yield the campaign label code", () => {
  assert.equal(
    safeCampaignDetail([{ loc: ["body", "label"], msg: "Value error, invalid_campaign_label", type: "value_error" }]),
    "invalid_campaign_label",
  );
  assert.equal(safeCampaignDetail([{ msg: "Field required" }]), undefined);
});
