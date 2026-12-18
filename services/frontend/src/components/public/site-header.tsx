"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu, Send, X } from "lucide-react";
import { BrandMark } from "@/components/branding/brand-mark";
import { buttonVariants } from "@/components/ui/button-variants";

export interface SiteHeaderLink {
  href: string;
  label: string;
}

interface SiteHeaderProps {
  brand: { name: string; logoUrl: string | null };
  links: SiteHeaderLink[];
  labels: {
    nav: string;
    telegram: string;
    menuOpen: string;
    menuClose: string;
  };
  headerCta: string;
  headerHref: string;
  telegramUrl: string | null;
}

export function SiteHeader({ brand, links, labels, headerCta, headerHref, telegramUrl }: SiteHeaderProps) {
  const pathname = usePathname();
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    setMenuOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!menuOpen) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setMenuOpen(false);
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [menuOpen]);

  function resolveLink(href: string): { href: string; anchor: boolean } {
    if (href.startsWith("/#")) {
      return { href: pathname === "/" ? href.slice(1) : href, anchor: true };
    }
    if (href.startsWith("#")) return { href, anchor: true };
    return { href, anchor: false };
  }

  function renderLink(link: SiteHeaderLink, className: string) {
    const resolved = resolveLink(link.href);
    if (resolved.anchor) {
      return (
        <a key={link.href} href={resolved.href} className={className} onClick={() => setMenuOpen(false)}>
          {link.label}
        </a>
      );
    }
    return (
      <Link key={link.href} href={resolved.href} className={className} onClick={() => setMenuOpen(false)}>
        {link.label}
      </Link>
    );
  }

  const linkClass =
    "rounded-md px-1.5 py-1.5 text-sm font-semibold text-muted-foreground transition-colors duration-150 hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background";

  return (
    <header className="fixed left-0 right-0 top-0 z-50 border-b border-border/60 bg-background/85 backdrop-blur-md">
      <div className="mx-auto grid h-16 max-w-6xl grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-3 px-4 sm:px-6">
        <Link
          href="/"
          className="col-start-1 flex min-w-0 items-center gap-2.5 justify-self-start rounded-md transition-opacity hover:opacity-80 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background"
        >
          <BrandMark name={brand.name} logoUrl={brand.logoUrl} size={32} />
          <span className="truncate text-base font-extrabold tracking-[0.03em] text-foreground sm:text-lg">
            {brand.name}
          </span>
        </Link>

        <nav
          className="col-start-2 hidden items-center gap-6 lg:flex"
          aria-label={labels.nav}
        >
          {links.map((link) => renderLink(link, linkClass))}
        </nav>

        <div className="col-start-3 flex items-center gap-1.5 justify-self-end sm:gap-2">
          {telegramUrl && (
            <a
              href={telegramUrl}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={labels.telegram}
              title={labels.telegram}
              className="hidden h-10 w-10 items-center justify-center rounded-lg text-muted-foreground transition-colors duration-150 hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background sm:inline-flex"
            >
              <Send size={22} strokeWidth={1.6} aria-hidden="true" />
            </a>
          )}
          <Link
            href={headerHref}
            className={buttonVariants({ variant: "secondary", size: "sm", className: "min-h-9 whitespace-nowrap px-3.5" })}
          >
            {headerCta}
          </Link>
          <button
            type="button"
            className="inline-flex h-10 w-10 items-center justify-center rounded-lg text-foreground transition-colors hover:bg-muted focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background lg:hidden"
            aria-label={menuOpen ? labels.menuClose : labels.menuOpen}
            aria-expanded={menuOpen}
            aria-controls="public-mobile-nav"
            onClick={() => setMenuOpen((open) => !open)}
          >
            {menuOpen ? <X size={22} strokeWidth={1.6} aria-hidden="true" /> : <Menu size={22} strokeWidth={1.6} aria-hidden="true" />}
          </button>
        </div>
      </div>

      <nav
        id="public-mobile-nav"
        aria-label={labels.nav}
        hidden={!menuOpen}
        className="absolute left-0 right-0 top-full border-b border-border/60 bg-background px-4 pb-4 pt-2 shadow-lg lg:hidden"
      >
        <div className="mx-auto flex max-w-6xl flex-col">
          {links.map((link) => {
            const resolved = resolveLink(link.href);
            const mobileClass =
              "rounded-md px-3 py-3 text-base font-semibold text-foreground transition-colors hover:bg-muted focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background";
            return resolved.anchor ? (
              <a key={link.href} href={resolved.href} className={mobileClass} onClick={() => setMenuOpen(false)}>
                {link.label}
              </a>
            ) : (
              <Link key={link.href} href={resolved.href} className={mobileClass} onClick={() => setMenuOpen(false)}>
                {link.label}
              </Link>
            );
          })}
        </div>
      </nav>
    </header>
  );
}
