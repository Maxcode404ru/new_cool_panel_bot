import assert from "node:assert/strict";
import test from "node:test";
import {
  groupPaymentMethodOptions,
  paymentOptionCoin,
  selectedHeleketCoin,
} from "./payment-method-options.ts";

function option(optionKey: string, minAmountRub: number) {
  return { option_key: optionKey, display_name: optionKey, min_amount_rub: minAmountRub };
}

test("extracts a coin from a Heleket option key", () => {
  assert.equal(paymentOptionCoin("USDT:TRC20"), "USDT");
  assert.equal(paymentOptionCoin(" usdt:solana "), "USDT");
  assert.equal(paymentOptionCoin("BTC"), "BTC");
  assert.equal(paymentOptionCoin(":"), null);
});

test("groups network options by coin without using local minimum thresholds", () => {
  const groups = groupPaymentMethodOptions([
    option("USDT:TRC20", 100),
    option("USDT:SOLANA", 150),
    option("BTC:BITCOIN", 200),
    option("usdt", 75),
  ]);

  assert.deepEqual(groups.map(({ coin, options }) => [coin, options.length]), [
    ["USDT", 3],
    ["BTC", 1],
  ]);
  assert.equal(groups[0]?.representative.option_key, "USDT:TRC20");
  assert.equal(Object.hasOwn(groups[0] ?? {}, "minAmountRub"), false);
});

test("selects the requested coin or falls back to the first group", () => {
  const options = [option("USDT:TRC20", 100), option("BTC:BITCOIN", 200)];
  assert.equal(selectedHeleketCoin(options, options[1]), "BTC");
  assert.equal(selectedHeleketCoin(options), "USDT");
  assert.equal(selectedHeleketCoin([]), null);
});
