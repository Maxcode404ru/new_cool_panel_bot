import assert from "node:assert/strict";
import test from "node:test";
import { execFileSync } from "node:child_process";
import {
  addTicketImages,
  createSupportMessageFormData,
  mapTicketMessageError,
  prepareSupportMessageForm,
  supportMessageImageUrls,
} from "./support.ts";
import { isSupportMultiImageEnabled } from "./support-config.ts";
import { forwardSupportMessage } from "./support-proxy.ts";

function image(name: string, type = "image/png", bytes = 3): File {
  return new File([new Uint8Array(bytes)], name, { type });
}

const translatedErrors = {
  empty_message_error: "empty",
  message_too_long_error: "long",
  closed_notice: "closed",
  invalid_image_error: "invalid image",
  too_many_images_error: "too many in one message",
  too_many_ticket_images_error: "ticket image limit",
  daily_image_limit_error: "daily image limit",
  send_error: "send failed",
};

test("multi-image form uses repeatable images fields and reaches the mocked support API", async () => {
  const files = Array.from({ length: 10 }, (_, index) => image(`${index}.png`));
  const outgoing = createSupportMessageFormData("  Details  ", files, true);
  let called = false;

  const result = await forwardSupportMessage(outgoing, true, async (form) => {
    called = true;
    assert.equal(form.get("text"), "Details");
    assert.equal(form.get("image"), null);
    assert.deepEqual(form.getAll("images"), files);
    return { id: 42 };
  });

  assert.deepEqual(result, { ok: true, value: { id: 42 } });
  assert.equal(called, true);
});

test("single-image mode stays compatible and rejects repeatable image fields before the API call", async () => {
  const legacyForm = createSupportMessageFormData("", [image("legacy.png")], false);
  const legacy = prepareSupportMessageForm(legacyForm, false);
  assert.equal(legacy.ok, true);
  if (legacy.ok) {
    assert.ok(legacy.form.get("image") instanceof File);
    assert.deepEqual(legacy.form.getAll("images"), []);
  }

  const newerForm = createSupportMessageFormData("", [image("one.png"), image("two.png")], true);
  let called = false;
  const result = await forwardSupportMessage(newerForm, false, async () => {
    called = true;
    return "unexpected";
  });
  assert.deepEqual(result, { ok: false, error: "invalid_body" });
  assert.equal(called, false);
});

test("the proxy rejects more than ten images without calling the mocked backend", async () => {
  const form = createSupportMessageFormData("", Array.from({ length: 11 }, (_, index) => image(`${index}.png`)), true);
  let called = false;
  const result = await forwardSupportMessage(form, true, async () => {
    called = true;
    return null;
  });
  assert.deepEqual(result, { ok: false, error: "too_many_images" });
  assert.equal(called, false);
});

test("multi-image picker validates each file and caps selection at ten", () => {
  const firstTen = Array.from({ length: 10 }, (_, index) => image(`${index}.png`));
  const accepted = addTicketImages([], firstTen);
  assert.equal(accepted.images.length, 10);
  assert.equal(accepted.problem, null);

  const overLimit = addTicketImages(accepted.images, [image("eleventh.png")]);
  assert.equal(overLimit.images.length, 10);
  assert.equal(overLimit.problem, "limit");

  const invalid = addTicketImages([], [image("bad.gif", "image/gif")]);
  assert.equal(invalid.images.length, 0);
  assert.equal(invalid.problem, "type");
});

test("render helpers produce every image URL in upload order and preserve the legacy endpoint", () => {
  assert.deepEqual(
    supportMessageImageUrls("/api/cabinet/support", 8, 21, [5, 3, 7], true),
    [
      "/api/cabinet/support/tickets/8/messages/21/images/5",
      "/api/cabinet/support/tickets/8/messages/21/images/3",
      "/api/cabinet/support/tickets/8/messages/21/images/7",
    ],
  );
  assert.deepEqual(supportMessageImageUrls("/api/cabinet/admin/support", 8, 21, undefined, true), [
    "/api/cabinet/admin/support/tickets/8/messages/21/image",
  ]);
  assert.deepEqual(supportMessageImageUrls("/api/cabinet/support", 8, 21, [0, "5", -1], true), []);
});

test("server rendering emits all cabinet and admin image IDs", () => {
  const renderScript = `
    import { createElement } from "react";
    import ReactDOMServer from "react-dom/server";
    import { SupportMessageImages } from "./src/components/cabinet/support/support-message-images.ts";
    const render = (basePath, imageIds, hasImage = true) => ReactDOMServer.renderToStaticMarkup(createElement(SupportMessageImages, {
      basePath, ticketId: 8, messageId: 21, imageIds, hasImage, onOpen: () => {},
    }));
    console.log(JSON.stringify([
      render("/api/cabinet/support", [5, 3, 7]),
      render("/api/cabinet/admin/support", [11, 12]),
      render("/api/cabinet/support", [], false),
      render("/api/cabinet/support", undefined),
    ]));
  `;
  const [cabinetMarkup, adminMarkup, emptyMarkup, legacyMarkup] = JSON.parse(execFileSync(process.execPath, [
    "--experimental-strip-types",
    "--input-type=module",
    "-e",
    renderScript,
  ], { encoding: "utf8" })) as [string, string, string, string];
  assert.match(cabinetMarkup, /src="\/api\/cabinet\/support\/tickets\/8\/messages\/21\/images\/5"/);
  assert.match(cabinetMarkup, /src="\/api\/cabinet\/support\/tickets\/8\/messages\/21\/images\/3"/);
  assert.match(cabinetMarkup, /src="\/api\/cabinet\/support\/tickets\/8\/messages\/21\/images\/7"/);
  assert.equal((cabinetMarkup.match(/<img /g) ?? []).length, 3);

  assert.match(adminMarkup, /src="\/api\/cabinet\/admin\/support\/tickets\/8\/messages\/21\/images\/11"/);
  assert.match(adminMarkup, /src="\/api\/cabinet\/admin\/support\/tickets\/8\/messages\/21\/images\/12"/);
  assert.equal((adminMarkup.match(/<img /g) ?? []).length, 2);
  assert.equal(emptyMarkup, "");
  assert.match(legacyMarkup, /src="\/api\/cabinet\/support\/tickets\/8\/messages\/21\/image"/);
});

test("all support image limit response codes have localized error mappings", () => {
  assert.equal(mapTicketMessageError(translatedErrors, "too_many_images"), translatedErrors.too_many_images_error);
  assert.equal(mapTicketMessageError(translatedErrors, "too_many_ticket_images"), translatedErrors.too_many_ticket_images_error);
  assert.equal(mapTicketMessageError(translatedErrors, "daily_image_limit"), translatedErrors.daily_image_limit_error);
});

test("multi-image capability is opt-in until the backend migration is released", () => {
  assert.equal(isSupportMultiImageEnabled(undefined), false);
  assert.equal(isSupportMultiImageEnabled("false"), false);
  assert.equal(isSupportMultiImageEnabled("true"), true);
});
