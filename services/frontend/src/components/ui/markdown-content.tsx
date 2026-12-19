import { cn } from "@/lib/utils";
import { renderLimitedMarkdown, renderMarkdown } from "@/lib/markdown";

interface MarkdownContentProps {
  children: string;
  className?: string;
  limited?: boolean;
}

/** Shared safe renderer for backend-authored Markdown content. */
export function MarkdownContent({ children, className, limited = false }: MarkdownContentProps) {
  const html = limited ? renderLimitedMarkdown(children) : renderMarkdown(children);
  return <div className={cn("markdown-content", className)} dangerouslySetInnerHTML={{ __html: html }} />;
}
