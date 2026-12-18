"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";

export interface LandingFaqViewItem {
  id: string;
  question: string;
  answerHtml: string;
}

export function LandingFaq({ items }: { items: LandingFaqViewItem[] }) {
  const [openId, setOpenId] = useState<string | null>(null);

  return (
    <div className="mx-auto mt-10 max-w-3xl border-t border-border">
      {items.map((item) => {
        const open = openId === item.id;
        const panelId = `landing-faq-${item.id}`;
        return (
          <div key={item.id} className="border-b border-border">
            <h3>
              <button
                type="button"
                aria-expanded={open}
                aria-controls={panelId}
                onClick={() => setOpenId(open ? null : item.id)}
                className="flex w-full items-center justify-between gap-6 px-1 py-5 text-left text-base font-bold text-foreground transition-colors hover:text-accent-bright focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background sm:text-lg"
              >
                <span>{item.question}</span>
                <span
                  aria-hidden="true"
                  className="shrink-0 text-2xl font-light leading-none text-accent-bright"
                >
                  {open ? "−" : "+"}
                </span>
              </button>
            </h3>
            <div
              id={panelId}
              aria-hidden={!open}
              inert={!open}
              className={cn(
                "grid transition-[grid-template-rows] duration-300 ease-out motion-reduce:transition-none",
                open ? "grid-rows-[1fr]" : "grid-rows-[0fr]",
              )}
            >
              <div className="overflow-hidden">
                <div
                  className="markdown-content px-1 pb-6 pr-8 text-sm leading-relaxed text-muted-foreground sm:text-base"
                  dangerouslySetInnerHTML={{ __html: item.answerHtml }}
                />
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
