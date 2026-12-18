/**
 * The information pages accept a deliberately small Markdown subset. This
 * helper produces the plain text used in titles, descriptions and JSON-LD.
 */
export function markdownToPlainText(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/<https?:\/\/[^>]+>/g, " ")
    .replace(/^[ \t]{0,3}(?:#{1,6}|[-+*>]|\d+[.)])[ \t]+/gm, "")
    .replace(/[`*_~]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

/** A short, human-readable title derived from backend Markdown. */
export function markdownTitle(markdown: string, fallback: string, maxLength = 90): string {
  const firstLine = markdown
    .split(/\r?\n/)
    .map((line) => markdownToPlainText(line))
    .find(Boolean);
  const title = firstLine || markdownToPlainText(markdown) || fallback;
  return title.length > maxLength ? `${title.slice(0, Math.max(1, maxLength - 1)).trimEnd()}…` : title;
}

/** A bounded description/excerpt derived from backend Markdown. */
export function markdownExcerpt(markdown: string, fallback: string, maxLength = 180): string {
  const text = markdownToPlainText(markdown) || fallback;
  return text.length > maxLength ? `${text.slice(0, Math.max(1, maxLength - 1)).trimEnd()}…` : text;
}
