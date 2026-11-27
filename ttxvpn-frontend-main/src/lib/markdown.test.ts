import assert from "node:assert/strict";
import test from "node:test";
import { renderLimitedMarkdown, renderMarkdown } from "./markdown.ts";

test("renderMarkdown formats common block and inline Markdown", () => {
  const html = renderMarkdown(
    "# Terms\n\n## Access\n\nUse **bold**, _italic_, `code`, and [the site](https://example.com).\n\n- First item\n- Second item\n\n1. One\n2. Two\n\n> A quoted note\n\n```ts\nconst value = 1 < 2;\n```"
  );

  assert.match(html, /<h1[^>]*>Terms<\/h1>/);
  assert.match(html, /<h2[^>]*>Access<\/h2>/);
  assert.match(html, /<strong>bold<\/strong>/);
  assert.match(html, /<em>italic<\/em>/);
  assert.match(html, /<code class="[^"]*">code<\/code>/);
  assert.match(html, /<a href="https:\/\/example\.com"[^>]*>the site<\/a>/);
  assert.match(html, /<ul[^>]*><li>First item<\/li><li>Second item<\/li><\/ul>/);
  assert.match(html, /<ol[^>]*><li>One<\/li><li>Two<\/li><\/ol>/);
  assert.match(html, /<blockquote[^>]*>A quoted note<\/blockquote>/);
  assert.match(html, /<pre[^>]*><code>const value = 1 &lt; 2;<\/code><\/pre>/);
});

test("renderMarkdown escapes HTML and rejects unsafe links", () => {
  const html = renderMarkdown(
    '<script>alert("xss")</script>\n\n[unsafe](javascript:alert(1))\n\n[safe](https://example.com/?a=1&b=2)'
  );

  assert.match(html, /&lt;script&gt;alert\(&quot;xss&quot;\)&lt;\/script&gt;/);
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /\[unsafe\]\(javascript:alert\(1\)\)/);
  assert.match(html, /href="https:\/\/example\.com\/\?a=1&amp;b=2"/);
});

test("renderMarkdown normalizes line endings and leaves unsupported constructs as text", () => {
  const html = renderMarkdown("First\r\n\r\n![image](https://example.com/image.png)\r\n\r\n### Heading");

  assert.match(html, />First<\/p>/);
  assert.match(html, /!\[image\]\(https:\/\/example\.com\/image\.png\)/);
  assert.match(html, /<h3[^>]*>Heading<\/h3>/);
  assert.doesNotMatch(html, /<img/);
});

test("renderLimitedMarkdown stays faithful to Telegram broadcast syntax", () => {
  const html = renderLimitedMarkdown("# Heading\n\n**bold** _italic_ `code`\n\n- literal list marker");

  assert.match(html, /# Heading/);
  assert.match(html, /<strong>bold<\/strong>/);
  assert.match(html, /<em>italic<\/em>/);
  assert.match(html, /<code class="[^"]*">code<\/code>/);
  assert.match(html, /- literal list marker/);
  assert.match(html, /<br\/>/);
});
