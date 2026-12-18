import assert from "node:assert/strict";
import test from "node:test";
import { adminLocationInput } from "./admin-location-input.ts";

test("new and moved locations omit sort_order so the backend appends them", () => {
  assert.deepEqual(adminLocationInput("squad", "Helsinki", "fi"), {
    squad_id: "squad", name: "Helsinki", country_code: "fi",
  });
});
