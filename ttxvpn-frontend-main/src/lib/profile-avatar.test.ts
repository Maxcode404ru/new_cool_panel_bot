import assert from "node:assert/strict";
import test from "node:test";
import { profileAvatarInitial, profileAvatarUrl } from "./profile-avatar.ts";

test("avatar initial takes the first letter of the name only", () => {
  assert.equal(profileAvatarInitial({ first_name: "Алексей", last_name: "Иванов", username: null, email: null }, "—"), "А");
  assert.equal(profileAvatarInitial({ first_name: "John", last_name: "Doe", username: "jdoe", email: null }, "—"), "J");
});

test("avatar initial falls back to username, then email, then display name", () => {
  assert.equal(profileAvatarInitial({ first_name: null, last_name: null, username: "  max  ", email: null }, "—"), "M");
  assert.equal(profileAvatarInitial({ first_name: null, last_name: null, username: null, email: "user@mail.ru" }, "—"), "U");
  assert.equal(profileAvatarInitial({ first_name: null, last_name: null, username: null, email: null }, " fallback "), "F");
});

test("avatar initial returns ? when no usable source exists", () => {
  assert.equal(profileAvatarInitial({ first_name: null, last_name: null, username: null, email: null }, "  "), "?");
  assert.equal(profileAvatarInitial({ first_name: "", last_name: "", username: "", email: "" }, ""), "?");
});

test("avatar url accepts only non-empty https links", () => {
  assert.equal(profileAvatarUrl("https://t.me/i/userpic/320/user.jpg"), "https://t.me/i/userpic/320/user.jpg");
  assert.equal(profileAvatarUrl("  https://t.me/i/userpic/320/user.jpg  "), "https://t.me/i/userpic/320/user.jpg");
  assert.equal(profileAvatarUrl("http://t.me/i/userpic/320/user.jpg"), null);
  assert.equal(profileAvatarUrl("javascript:alert(1)"), null);
  assert.equal(profileAvatarUrl(null), null);
  assert.equal(profileAvatarUrl("   "), null);
});
