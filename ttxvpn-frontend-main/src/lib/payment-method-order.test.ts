import assert from "node:assert/strict";
import test from "node:test";
import { movePaymentMethod } from "./payment-method-order.ts";

test("moves a payment method to the requested display position", () => {
  const methods = [{ id: 1 }, { id: 2 }, { id: 3 }];
  assert.deepEqual(movePaymentMethod(methods, 1, 3), [{ id: 2 }, { id: 3 }, { id: 1 }]);
});

test("keeps payment methods unchanged when a drag target is missing", () => {
  const methods = [{ id: 1 }, { id: 2 }];
  assert.deepEqual(movePaymentMethod(methods, 1, 99), methods);
});
