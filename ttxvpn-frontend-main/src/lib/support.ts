export function categoryLabel(labels: Record<string, string>, value: string): string {
  return labels[`category_${value}`] ?? value;
}

// Same fallback approach as categoryLabel — a category without a known hint
// simply renders no hint text instead of a missing-key error.
export function categoryHint(labels: Record<string, string>, value: string): string | null {
  return labels[`category_${value}_hint`] ?? null;
}

export function sortCategories(categories: string[]): string[] {
  return [...categories].sort((a, b) => Number(a === "other") - Number(b === "other"));
}

export const CHAT_BACKGROUND_PATTERN = "/patterns/games.svg";

export function extractImageFromClipboard(clipboardData: DataTransfer | null): File | null {
  const items = clipboardData?.items;
  if (!items) return null;
  for (const item of items) {
    if (item.type.startsWith("image/")) {
      return item.getAsFile();
    }
  }
  return null;
}

export const TICKET_IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"];
export const TICKET_IMAGE_MAX_MB = 10;
export const TICKET_MESSAGE_MAX_IMAGES = 10;

export type TicketImageProblem = "type" | "size";
export type TicketImageSelectionProblem = TicketImageProblem | "limit";

export function validateTicketImage(file: File): TicketImageProblem | null {
  if (!TICKET_IMAGE_TYPES.includes(file.type)) return "type";
  if (file.size > TICKET_IMAGE_MAX_MB * 1024 * 1024) return "size";
  return null;
}

export function addTicketImages(
  current: File[],
  incoming: File[],
  maxImages = TICKET_MESSAGE_MAX_IMAGES,
): { images: File[]; problem: TicketImageSelectionProblem | null } {
  const images = [...current];
  let problem: TicketImageSelectionProblem | null = null;

  for (const file of incoming) {
    const fileProblem = validateTicketImage(file);
    if (fileProblem) {
      problem ??= fileProblem;
      continue;
    }
    if (images.length >= maxImages) {
      problem ??= "limit";
      break;
    }
    images.push(file);
  }

  return { images, problem };
}

export function supportMessageImageUrls(
  basePath: string,
  ticketId: number,
  messageId: number,
  imageIds: unknown,
  hasImage: boolean,
): string[] {
  const messagePath = `${basePath}/tickets/${ticketId}/messages/${messageId}`;
  if (Array.isArray(imageIds)) {
    return imageIds
      .filter((id): id is number => typeof id === "number" && Number.isInteger(id) && id > 0)
      .map((id) => `${messagePath}/images/${id}`);
  }
  return hasImage ? [`${messagePath}/image`] : [];
}

export function createSupportMessageFormData(text: string, images: File[], multipleImagesEnabled: boolean): FormData {
  const form = new FormData();
  if (text.trim()) form.set("text", text.trim());
  if (multipleImagesEnabled) {
    for (const image of images) form.append("images", image);
  } else if (images[0]) {
    form.set("image", images[0]);
  }
  return form;
}

export type SupportMessageFormResult =
  | { ok: true; form: FormData }
  | { ok: false; error: "invalid_body" | "too_many_images" };

export function prepareSupportMessageForm(incoming: FormData, multipleImagesEnabled: boolean): SupportMessageFormResult {
  const textParts = incoming.getAll("text");
  const legacyImages = incoming.getAll("image");
  const images = incoming.getAll("images");
  if (
    textParts.length > 1 ||
    (textParts.length === 1 && typeof textParts[0] !== "string") ||
    legacyImages.some((image) => !(image instanceof File)) ||
    images.some((image) => !(image instanceof File)) ||
    legacyImages.length > 1 ||
    (!multipleImagesEnabled && images.length > 0)
  ) {
    return { ok: false, error: "invalid_body" };
  }

  const text = textParts[0] as string | undefined;
  const imageCount = legacyImages.length + images.length;
  if (imageCount > TICKET_MESSAGE_MAX_IMAGES) {
    return { ok: false, error: "too_many_images" };
  }
  if (!text?.trim() && imageCount === 0) {
    return { ok: false, error: "invalid_body" };
  }

  const form = new FormData();
  if (text) form.set("text", text);
  for (const image of legacyImages) form.append("image", image as File);
  for (const image of images) form.append("images", image as File);
  return { ok: true, form };
}

// Structural typing lets this take either Translations["support"] or
// Translations["admin_support"] — both carry the same two keys.
export function imageProblemMessage(
  t: { invalid_image_error: string; invalid_image_size_error: string },
  problem: TicketImageProblem
): string {
  return problem === "size" ? t.invalid_image_size_error : t.invalid_image_error;
}

// Shared server-error mapper for the ticket create/reply/message endpoints —
// same detail codes across /me/support and /admin/support.
export function mapTicketMessageError(
  t: {
    empty_message_error: string;
    message_too_long_error: string;
    closed_notice: string;
    invalid_image_error: string;
    too_many_images_error: string;
    too_many_ticket_images_error: string;
    daily_image_limit_error: string;
    send_error: string;
  },
  detail: unknown
): string {
  if (typeof detail === "string") {
    if (detail === "empty_message") return t.empty_message_error;
    if (detail === "message_too_long") return t.message_too_long_error;
    if (detail === "ticket_closed") return t.closed_notice;
    if (detail === "too_many_images") return t.too_many_images_error;
    if (detail === "too_many_ticket_images") return t.too_many_ticket_images_error;
    if (detail === "daily_image_limit") return t.daily_image_limit_error;
    if (detail.startsWith("invalid_image")) return t.invalid_image_error;
  }
  return t.send_error;
}
