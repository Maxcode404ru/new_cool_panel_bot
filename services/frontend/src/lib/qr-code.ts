export const BRANDED_QR_MAX_DATA_LENGTH = 2048;
export const BRANDED_QR_PATH = "/api/branding/qr";

/** Same-origin path for the backend-rendered branded QR image. */
export function brandedQrPath(data: string, theme?: "light" | "dark"): string | null {
  if (data.length === 0 || data.length > BRANDED_QR_MAX_DATA_LENGTH) return null;
  return `${BRANDED_QR_PATH}?data=${encodeURIComponent(data)}${theme ? `&theme=${theme}` : ""}`;
}

export function isPngContentType(value: string | null): boolean {
  return value?.split(";", 1)[0].trim().toLowerCase() === "image/png";
}
