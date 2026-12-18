import assert from "node:assert/strict";
import test from "node:test";
import { backupErrorCode } from "./admin-backup-errors.ts";

test("known backup contract errors stay available to the UI", () => {
  assert.equal(backupErrorCode(409, "backup_storage_name_exists"), "backup_storage_name_exists");
  assert.equal(backupErrorCode(409, "pitr_switch_requires_operator"), "pitr_switch_requires_operator");
  assert.equal(backupErrorCode(503, "backup_settings_unavailable"), "backup_settings_unavailable");
});

test("backend field validation is narrowed to stable frontend codes", () => {
  assert.equal(backupErrorCode(422, [{ loc: ["body", "database_time"] }]), "invalid_backup_time");
  assert.equal(backupErrorCode(422, [{ loc: ["body", "retention_days"] }]), "invalid_backup_retention");
  assert.equal(backupErrorCode(422, [{ loc: ["body", "access_key"] }]), "invalid_storage_credentials");
  assert.equal(backupErrorCode(422, [{ loc: ["body", "unknown"] }]), "validation_error");
});

test("unknown details never leak from the backend", () => {
  assert.equal(backupErrorCode(400, "internal stack trace"), "request_failed");
  assert.equal(backupErrorCode(404, "storage-object-secret"), "not_found_error");
  assert.equal(backupErrorCode(409, "constraint uq_backup_storage_location"), "conflict_error");
  assert.equal(backupErrorCode(502, "EndpointConnectionError"), "unavailable_error");
  assert.equal(backupErrorCode(500, "anything"), "request_failed");
});
