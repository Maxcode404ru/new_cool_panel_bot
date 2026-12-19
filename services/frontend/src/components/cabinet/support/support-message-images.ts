import { createElement } from "react";
import { supportMessageImageUrls } from "../../../lib/support.ts";

export interface SupportMessageImagesProps {
  basePath: string;
  ticketId: number;
  messageId: number;
  imageIds?: unknown;
  hasImage: boolean;
  onOpen: (src: string) => void;
}

export function SupportMessageImages({ basePath, ticketId, messageId, imageIds, hasImage, onOpen }: SupportMessageImagesProps) {
  const urls = supportMessageImageUrls(basePath, ticketId, messageId, imageIds, hasImage);
  if (urls.length === 0) return null;
  return createElement(
    "div",
    { className: "mt-1.5 flex flex-wrap gap-2" },
    ...urls.map((src, index) =>
      createElement("img", {
        key: `${messageId}-image-${index}`,
        src,
        alt: "",
        onClick: () => onOpen(src),
        className: "max-w-[160px] max-h-[160px] object-cover rounded-lg cursor-zoom-in hover:opacity-90 transition-opacity",
      }),
    ),
  );
}
