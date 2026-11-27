import test from "node:test";
import assert from "node:assert/strict";
import { adminPlanSaveError, adminPlanSaveErrorMessage } from "./admin-plan-errors.ts";

const saveErrors = {
  icon_download_error: "Не удалось загрузить флаг",
  duplicate_plan_name_error: "Тариф с таким названием уже существует",
  invalid_plan_name_error: "Укажите название тарифа",
  save_error: "Не удалось сохранить тариф",
};

test("maps duplicate plan name conflicts from create and rename responses", () => {
  assert.equal(adminPlanSaveError(409, "duplicate_plan_name"), "duplicate_plan_name");
  assert.equal(adminPlanSaveError(409, "invalid_plan_name"), null);
  assert.equal(adminPlanSaveError(422, "duplicate_plan_name"), null);
});

test("maps invalid plan name rejections without hiding unrelated validation errors", () => {
  assert.equal(adminPlanSaveError(422, "invalid_plan_name"), "invalid_plan_name");
  assert.equal(adminPlanSaveError(422, "invalid_plan_location_icon"), "icon_unavailable");
  assert.equal(adminPlanSaveError(422, "invalid_plan_location_id"), null);
  assert.equal(adminPlanSaveError(400, "invalid_plan_name"), null);
});

test("shows specific localized plan save messages", () => {
  assert.equal(adminPlanSaveErrorMessage("duplicate_plan_name", saveErrors), saveErrors.duplicate_plan_name_error);
  assert.equal(adminPlanSaveErrorMessage("invalid_plan_name", saveErrors), saveErrors.invalid_plan_name_error);
  assert.equal(adminPlanSaveErrorMessage("icon_unavailable", saveErrors), saveErrors.icon_download_error);
  assert.equal(adminPlanSaveErrorMessage("create_failed", saveErrors), saveErrors.save_error);
  assert.equal(adminPlanSaveErrorMessage(undefined, saveErrors), saveErrors.save_error);
});
