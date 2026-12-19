import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  buildDeviceLimitAnswer,
  isDeviceLimitLandingFaqQuestion,
  prepareLandingFaq,
  resolveLandingFaq,
  shouldHideLandingFaqQuestion,
  type DeviceLimitAnswerCopy,
} from "./landing-faq.ts";
import type { CabinetPlan } from "./api/plans.ts";

function deviceCopy(lang: "ru" | "en"): DeviceLimitAnswerCopy {
  const data = JSON.parse(readFileSync(new URL(`../locales/${lang}.json`, import.meta.url), "utf8"));
  return data.public_site.home.faq.device_answer as DeviceLimitAnswerCopy;
}

function plan(overrides: Partial<CabinetPlan>): CabinetPlan {
  return {
    id: 1,
    name: "PLUS",
    short_name: "plus",
    price: "149.00",
    duration_days: 30,
    traffic_limit_bytes: null,
    device_limit: 5,
    device_limit_max: 10,
    plan_type: "periodic",
    periods: [],
    ...overrides,
  };
}

test("removes the outdated subscription-update question in RU and EN forms", () => {
  for (const question of [
    "Что делать, если подписка не обновляется?",
    "  что делать, если подписка не обновляется ",
    "What should I do if my subscription does not update?",
    "What should I do if my subscription isn't updating?",
  ]) {
    assert.equal(shouldHideLandingFaqQuestion(question), true, question);
  }
  assert.equal(shouldHideLandingFaqQuestion("На скольких устройствах можно использовать VPN?"), false);
});

test("detects the device-limit question across locales", () => {
  assert.equal(isDeviceLimitLandingFaqQuestion("На скольких устройствах можно использовать VPN?"), true);
  assert.equal(isDeviceLimitLandingFaqQuestion("How many devices can I use the VPN on?"), true);
  assert.equal(isDeviceLimitLandingFaqQuestion("Как оплатить тариф?"), false);
});

test("builds the adaptive device answer from backend plans and locale templates", () => {
  const plans = [
    plan({ id: 1, name: "PLUS", display_name: "PLUS", device_limit: 5 }),
    plan({ id: 2, name: "PRO", display_name: "PRO", device_limit: 10 }),
  ];
  assert.equal(
    buildDeviceLimitAnswer(plans, "ru", deviceCopy("ru")),
    "Количество устройств зависит от тарифа: **PLUS** — 5 устройств, **PRO** — 10 устройств. Возможность добавить устройства и итоговые условия доступны в личном кабинете.",
  );
  assert.match(
    buildDeviceLimitAnswer(plans, "en", deviceCopy("en")) ?? "",
    /PLUS\*\* — 5 devices, \*\*PRO\*\* — 10 devices/,
  );
  assert.equal(
    buildDeviceLimitAnswer([
      plan({ device_limit: 2 }),
      plan({ id: 2, name: "MAX", display_name: "MAX", device_limit: 4 }),
    ], "ru", deviceCopy("ru"))?.includes("2 устройства, **MAX** — 4 устройства"),
    true,
  );
  assert.equal(buildDeviceLimitAnswer([], "ru", deviceCopy("ru")), null);
});

test("prepareLandingFaq filters hidden questions and replaces only the device answer", () => {
  const plans = [plan({ display_name: "GO", device_limit: 3 })];
  const result = prepareLandingFaq(
    [
      { id: 1, question: "Что делать, если подписка не обновляется?", answer: "old" },
      { id: 2, question: "На скольких устройствах можно использовать VPN?", answer: "hardcoded" },
      { id: 3, question: "Где получить помощь?", answer: "В поддержке." },
    ],
    plans,
    "ru",
    deviceCopy("ru"),
  );
  assert.deepEqual(result.map((item) => item.id), ["2", "3"]);
  assert.match(result[0].answer, /\*\*GO\*\* — 3 устройства/);
  assert.equal(result[1].answer, "В поддержке.");
});

test("resolveLandingFaq uses localized fallback when backend items are missing or all filtered", () => {
  const fallback = [
    { id: "fallback-1", question: "На скольких устройствах можно использовать VPN?", answer: "fallback" },
    { id: "fallback-2", question: "Где получить помощь?", answer: "fallback help" },
  ];
  const plans = [plan({ display_name: "GO", device_limit: 5 })];

  for (const backendItems of [
    null,
    [],
    [{ id: 1, question: "Что делать, если подписка не обновляется?", answer: "old" }],
    [{ id: 1, question: "   ", answer: "   " }],
  ]) {
    const result = resolveLandingFaq({
      backendItems,
      fallbackItems: fallback,
      plans,
      lang: "ru",
      deviceAnswerCopy: deviceCopy("ru"),
    });
    assert.deepEqual(result.map((item) => item.id), ["fallback-1", "fallback-2"]);
    assert.match(result[0].answer, /\*\*GO\*\* — 5 устройств/);
  }
});
