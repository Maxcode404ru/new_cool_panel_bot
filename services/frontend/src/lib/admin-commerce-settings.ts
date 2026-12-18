export function parseIntegerInRange(value: string, min: number, max: number): number | null {
  if (!value.trim()) return null;
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed >= min && parsed <= max ? parsed : null;
}

export function parseDecimalInRange(
  value: string,
  min: number,
  max: number,
  maxDecimalPlaces: number,
): number | null {
  if (!value.trim()) return null;
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed < min || parsed > max) return null;
  const decimalPlaces = value.includes(".") ? value.split(".")[1].length : 0;
  return decimalPlaces <= maxDecimalPlaces ? parsed : null;
}
