const INLINE_CODE_CLASS = "bg-background/60 border border-border rounded px-1 py-0.5 text-xs";
const LINK_CLASS = "text-accent-bright underline hover:opacity-80";

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (character) => {
    switch (character) {
      case "&":
        return "&amp;";
      case "<":
        return "&lt;";
      case ">":
        return "&gt;";
      case '"':
        return "&quot;";
      case "'":
        return "&#39;";
      default:
        return character;
    }
  });
}

type EmphasisRule = [RegExp, string];

const CODE_SPAN_PATTERN = /`([^`\n]+)`/g;
const SAFE_LINK_PATTERN = /(?<!\!)\[([^\]\n]+)\]\((https?:\/\/[^\s)<>"']+)\)/g;
const TOKEN_PATTERN = /\u0000markdown-token-(\d+)\u0000/g;

const FULL_EMPHASIS_RULES: EmphasisRule[] = [
  [/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>"],
  [/__([^_\n]+)__/g, "<strong>$1</strong>"],
  [/(^|[^\w])_([^_\n]+)_(?!\w)/g, "$1<em>$2</em>"],
  [/(^|[^\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>"],
];

const TELEGRAM_EMPHASIS_RULES: EmphasisRule[] = [
  [/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>"],
  [/_([^_\n]+)_/g, "<em>$1</em>"],
];

function renderInlineWith(text: string, emphasisRules: EmphasisRule[]): string {
  const escaped = escapeHtml(text);
  const protectedTokens: string[] = [];

  function protect(html: string): string {
    const token = `\u0000markdown-token-${protectedTokens.length}\u0000`;
    protectedTokens.push(html);
    return token;
  }

  let html = escaped.replace(CODE_SPAN_PATTERN, (_match, code: string) =>
    protect(`<code class="${INLINE_CODE_CLASS}">${code}</code>`)
  );

  html = html.replace(SAFE_LINK_PATTERN, (_match, label: string, href: string) =>
    protect(`<a href="${href}" target="_blank" rel="noopener noreferrer" class="${LINK_CLASS}">${label}</a>`)
  );

  for (const [pattern, replacement] of emphasisRules) {
    html = html.replace(pattern, replacement);
  }

  return html.replace(TOKEN_PATTERN, (_match, index: string) => protectedTokens[Number(index)]);
}

function renderInline(text: string): string {
  return renderInlineWith(text, FULL_EMPHASIS_RULES);
}

function isUnorderedListItem(line: string): boolean {
  return /^ {0,3}[-+*]\s+/.test(line);
}

function isOrderedListItem(line: string): boolean {
  return /^ {0,3}\d+[.)]\s+/.test(line);
}

function isBlockStart(line: string): boolean {
  return (
    /^ {0,3}#{1,6}\s+/.test(line) ||
    /^ {0,3}(```|~~~)/.test(line) ||
    /^ {0,3}>/.test(line) ||
    isUnorderedListItem(line) ||
    isOrderedListItem(line) ||
    /^ {0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)
  );
}

function renderParagraph(lines: string[]): string {
  return `<p class="mb-3 last:mb-0">${renderInline(lines.join("\n"))}</p>`;
}

/**
 * Render the safe Markdown subset used by information pages and broadcasts.
 *
 * The input is always escaped before it becomes HTML. Raw HTML, unsafe links,
 * images, and other executable Markdown constructs are intentionally ignored.
 * Supported blocks are headings, paragraphs, unordered/ordered lists,
 * blockquotes, horizontal rules, and fenced code; inline syntax includes
 * strong/emphasis, code spans, and https/http links.
 */
export function renderMarkdown(text: string): string {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const blocks: string[] = [];
  let index = 0;

  while (index < lines.length) {
    const line = lines[index];

    if (!line.trim()) {
      index += 1;
      continue;
    }

    const fence = line.match(/^ {0,3}(```|~~~)(?:\s*[^`]*)?$/);
    if (fence) {
      const marker = fence[1];
      const codeLines: string[] = [];
      index += 1;
      while (index < lines.length && !new RegExp(`^ {0,3}${marker}`).test(lines[index])) {
        codeLines.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      blocks.push(
        `<pre class="overflow-x-auto rounded-lg border border-border bg-background/60 p-3 mb-3 text-xs leading-relaxed"><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`
      );
      continue;
    }

    const heading = line.match(/^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$/);
    if (heading) {
      const level = heading[1].length;
      const classes = {
        1: "text-xl font-bold tracking-tight mt-6 first:mt-0 mb-3",
        2: "text-lg font-semibold mt-5 first:mt-0 mb-2",
        3: "text-base font-semibold mt-4 first:mt-0 mb-2",
        4: "text-sm font-semibold mt-4 first:mt-0 mb-2",
        5: "text-sm font-medium mt-3 first:mt-0 mb-1.5",
        6: "text-xs font-semibold uppercase tracking-wide mt-3 first:mt-0 mb-1.5",
      }[level as 1 | 2 | 3 | 4 | 5 | 6];
      blocks.push(`<h${level} class="${classes}">${renderInline(heading[2])}</h${level}>`);
      index += 1;
      continue;
    }

    if (/^ {0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)) {
      blocks.push('<hr class="border-border/60 my-4" />');
      index += 1;
      continue;
    }

    if (/^ {0,3}>/.test(line)) {
      const quoteLines: string[] = [];
      while (index < lines.length) {
        const quote = lines[index].match(/^ {0,3}>\s?(.*)$/);
        if (!quote) break;
        quoteLines.push(quote[1]);
        index += 1;
      }
      blocks.push(`<blockquote class="border-l-2 border-accent-mid pl-4 text-muted-foreground mb-3">${renderInline(quoteLines.join("\n"))}</blockquote>`);
      continue;
    }

    if (isUnorderedListItem(line)) {
      const items: string[] = [];
      while (index < lines.length) {
        const item = lines[index].match(/^ {0,3}[-+*]\s+(.*)$/);
        if (!item) break;
        items.push(`<li>${renderInline(item[1])}</li>`);
        index += 1;
      }
      blocks.push(`<ul class="list-disc pl-5 space-y-1 mb-3">${items.join("")}</ul>`);
      continue;
    }

    if (isOrderedListItem(line)) {
      const items: string[] = [];
      while (index < lines.length) {
        const item = lines[index].match(/^ {0,3}\d+[.)]\s+(.*)$/);
        if (!item) break;
        items.push(`<li>${renderInline(item[1])}</li>`);
        index += 1;
      }
      blocks.push(`<ol class="list-decimal pl-5 space-y-1 mb-3">${items.join("")}</ol>`);
      continue;
    }

    const paragraphLines = [line];
    index += 1;
    while (index < lines.length && lines[index].trim() && !isBlockStart(lines[index])) {
      paragraphLines.push(lines[index]);
      index += 1;
    }
    blocks.push(renderParagraph(paragraphLines));
  }

  return blocks.join("");
}

/**
 * Render only the four inline constructs supported by Telegram broadcast
 * delivery. This keeps the admin broadcast preview faithful to what users
 * receive there; information pages use renderMarkdown above.
 */
export function renderLimitedMarkdown(text: string): string {
  return renderInlineWith(text, TELEGRAM_EMPHASIS_RULES).replace(/\n/g, "<br/>");
}
