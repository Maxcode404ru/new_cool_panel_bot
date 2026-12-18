import { isPlategaMethodId, type PlategaMethodId } from "./payment-method-utils.ts";

export interface PlategaTopupInput {
  amount: number;
  method_id: PlategaMethodId;
}

export interface PlategaPurchaseInput {
  plan_id: number;
  period_id: number;
  method_id: PlategaMethodId;
  device_addon_quantity?: number;
  is_gift?: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isPositiveId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

function isPositiveAmount(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}

export function parsePlategaTopupInput(value: unknown): PlategaTopupInput | null {
  if (!isRecord(value)) return null;
  if (!isPositiveAmount(value.amount) || !isPlategaMethodId(value.method_id)) return null;
  return { amount: value.amount, method_id: value.method_id };
}

export function parsePlategaPurchaseInput(value: unknown): PlategaPurchaseInput | null {
  if (!isRecord(value)) return null;
  const { plan_id, period_id, method_id, device_addon_quantity, is_gift } = value;
  if (!isPositiveId(plan_id) || !isPositiveId(period_id) || !isPlategaMethodId(method_id)) return null;
  if (device_addon_quantity !== undefined && (typeof device_addon_quantity !== "number" ||
      !Number.isSafeInteger(device_addon_quantity) || device_addon_quantity < 0)) return null;
  if (is_gift !== undefined && typeof is_gift !== "boolean") return null;
  return {
    plan_id,
    period_id,
    method_id,
    ...(device_addon_quantity !== undefined ? { device_addon_quantity } : {}),
    ...(is_gift !== undefined ? { is_gift } : {}),
  };
}
