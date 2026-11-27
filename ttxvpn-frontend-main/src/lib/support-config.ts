export function isSupportMultiImageEnabled(value = process.env.SUPPORT_MULTI_IMAGE_ENABLED): boolean {
  return value === "true";
}
