import assert from "node:assert/strict";
import test from "node:test";
import { renderLimitedMarkdown, renderMarkdown } from "./markdown.ts";

// ── characterization fixtures ──

const FIXTURES: { name: string; input: string; full: string; limited: string }[] = [
  {
    name: "escaping",
    input: "a & b < c > d \" e ' f",
    full: "<p class=\"mb-3 last:mb-0\">a &amp; b &lt; c &gt; d &quot; e &#39; f</p>",
    limited: "a &amp; b &lt; c &gt; d &quot; e &#39; f",
  },
  {
    name: "code_span",
    input: "use `a < b` here",
    full: "<p class=\"mb-3 last:mb-0\">use <code class=\"bg-background/60 border border-border rounded px-1 py-0.5 text-xs\">a &lt; b</code> here</p>",
    limited: "use <code class=\"bg-background/60 border border-border rounded px-1 py-0.5 text-xs\">a &lt; b</code> here",
  },
  {
    name: "link_https",
    input: "see [site](https://example.com/?a=1&b=2)",
    full: "<p class=\"mb-3 last:mb-0\">see <a href=\"https://example.com/?a=1&amp;b=2\" target=\"_blank\" rel=\"noopener noreferrer\" class=\"text-accent-bright underline hover:opacity-80\">site</a></p>",
    limited: "see <a href=\"https://example.com/?a=1&amp;b=2\" target=\"_blank\" rel=\"noopener noreferrer\" class=\"text-accent-bright underline hover:opacity-80\">site</a>",
  },
  {
    name: "link_http",
    input: "see [site](http://example.com)",
    full: "<p class=\"mb-3 last:mb-0\">see <a href=\"http://example.com\" target=\"_blank\" rel=\"noopener noreferrer\" class=\"text-accent-bright underline hover:opacity-80\">site</a></p>",
    limited: "see <a href=\"http://example.com\" target=\"_blank\" rel=\"noopener noreferrer\" class=\"text-accent-bright underline hover:opacity-80\">site</a>",
  },
  {
    name: "link_unsafe",
    input: "[x](javascript:alert(1))",
    full: "<p class=\"mb-3 last:mb-0\">[x](javascript:alert(1))</p>",
    limited: "[x](javascript:alert(1))",
  },
  {
    name: "image_ignored",
    input: "![alt](https://example.com/i.png)",
    full: "<p class=\"mb-3 last:mb-0\">![alt](https://example.com/i.png)</p>",
    limited: "![alt](https://example.com/i.png)",
  },
  {
    name: "bold_star",
    input: "**bold** text",
    full: "<p class=\"mb-3 last:mb-0\"><strong>bold</strong> text</p>",
    limited: "<strong>bold</strong> text",
  },
  {
    name: "bold_underscore",
    input: "__bold__ text",
    full: "<p class=\"mb-3 last:mb-0\"><strong>bold</strong> text</p>",
    limited: "_<em>bold</em>_ text",
  },
  {
    name: "em_underscore",
    input: "_em_ text",
    full: "<p class=\"mb-3 last:mb-0\"><em>em</em> text</p>",
    limited: "<em>em</em> text",
  },
  {
    name: "em_star",
    input: "*em* text",
    full: "<p class=\"mb-3 last:mb-0\"><em>em</em> text</p>",
    limited: "*em* text",
  },
  {
    name: "snake_case",
    input: "value_with_underscores here",
    full: "<p class=\"mb-3 last:mb-0\">value_with_underscores here</p>",
    limited: "value<em>with</em>underscores here",
  },
  {
    name: "link_in_bold",
    input: "**[site](https://example.com)**",
    full: "<p class=\"mb-3 last:mb-0\"><strong><a href=\"https://example.com\" target=\"_blank\" rel=\"noopener noreferrer\" class=\"text-accent-bright underline hover:opacity-80\">site</a></strong></p>",
    limited: "<strong><a href=\"https://example.com\" target=\"_blank\" rel=\"noopener noreferrer\" class=\"text-accent-bright underline hover:opacity-80\">site</a></strong>",
  },
  {
    name: "code_with_stars",
    input: "`**not bold**`",
    full: "<p class=\"mb-3 last:mb-0\"><code class=\"bg-background/60 border border-border rounded px-1 py-0.5 text-xs\">**not bold**</code></p>",
    limited: "<code class=\"bg-background/60 border border-border rounded px-1 py-0.5 text-xs\">**not bold**</code>",
  },
  {
    name: "multiline",
    input: "first line\nsecond line",
    full: "<p class=\"mb-3 last:mb-0\">first line\nsecond line</p>",
    limited: "first line<br/>second line",
  },
  {
    name: "mixed",
    input: "**b** _i_ `c` [l](https://e.com) & <tag>",
    full: "<p class=\"mb-3 last:mb-0\"><strong>b</strong> <em>i</em> <code class=\"bg-background/60 border border-border rounded px-1 py-0.5 text-xs\">c</code> <a href=\"https://e.com\" target=\"_blank\" rel=\"noopener noreferrer\" class=\"text-accent-bright underline hover:opacity-80\">l</a> &amp; &lt;tag&gt;</p>",
    limited: "<strong>b</strong> <em>i</em> <code class=\"bg-background/60 border border-border rounded px-1 py-0.5 text-xs\">c</code> <a href=\"https://e.com\" target=\"_blank\" rel=\"noopener noreferrer\" class=\"text-accent-bright underline hover:opacity-80\">l</a> &amp; &lt;tag&gt;",
  },
];

test("renderMarkdown preserves expected HTML for characterization inputs", () => {
  for (const fixture of FIXTURES) {
    assert.equal(renderMarkdown(fixture.input), fixture.full, fixture.name);
  }
});

test("renderLimitedMarkdown preserves expected inline HTML for characterization inputs", () => {
  for (const fixture of FIXTURES) {
    assert.equal(renderLimitedMarkdown(fixture.input), fixture.limited, fixture.name);
  }
});
