import assert from "node:assert/strict";
import test from "node:test";
import { campaignBotLink, campaignWebLink } from "./campaign-links.ts";

test("campaign bot links use the plain label without the legacy c_ prefix", () => {
  assert.equal(campaignBotLink("twentur_bot", "spring-2026"), "https://t.me/twentur_bot?start=spring-2026");
  assert.equal(campaignBotLink("@twentur_bot", " promo_1 "), "https://t.me/twentur_bot?start=promo_1");
  assert.doesNotMatch(campaignBotLink("twentur_bot", "spring-2026") ?? "", /start=c_/);
});

test("campaign bot links are omitted without a bot username or label", () => {
  for (const bot of [null, undefined, "", "   "]) assert.equal(campaignBotLink(bot, "spring-2026"), null);
  for (const label of [null, undefined, "", "   "]) assert.equal(campaignBotLink("twentur_bot", label), null);
});

test("website campaign links keep the /c/<label> path", () => {
  assert.equal(campaignWebLink("https://vpn.example.com", "spring-2026"), "https://vpn.example.com/c/spring-2026");
  assert.equal(campaignWebLink("https://vpn.example.com/", "spring-2026"), "https://vpn.example.com/c/spring-2026");
  assert.equal(campaignWebLink("", "spring-2026"), null);
  assert.equal(campaignWebLink("https://vpn.example.com", null), null);
});
