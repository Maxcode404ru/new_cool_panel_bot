"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Menu, X } from "lucide-react";
import { LangSwitcher } from "@/components/layout/lang-switcher";
import { NotificationsBell } from "@/components/cabinet/notifications-bell";
import { NavIcon } from "@/components/cabinet/nav-icon";
import { BrandMark } from "@/components/branding/brand-mark";
import { ConfirmModal } from "@/components/ui/confirm-modal";
import { MenuPresence, MenuReveal, ModalPresence } from "@/components/ui/modal-motion";
import { Presence, Reveal } from "@/components/ui/presence";
import { SharedHighlight } from "@/components/ui/shared-highlight";
import { cn } from "@/lib/utils";
import { ASSETS } from "@/lib/assets";
import { EASE_OUT, SELECTION_TRANSITION } from "@/lib/motion";
import type { Translations, Locale } from "@/lib/i18n";
import { hasTelegramMiniAppInitData } from "@/lib/telegram-mini-app";
import { loadTelegramWebApp } from "@/lib/telegram-web-app-loader";
import { useTelegramMiniApp } from "@/components/cabinet/telegram-mini-app-session-guard";
import { useBranding } from "@/components/branding/branding-provider";

const ICONS = {
  home: ASSETS.navHome,
  subscription: ASSETS.navSubscription,
  balance: ASSETS.navBalance,
  referrals: ASSETS.navReferrals,
  support: ASSETS.navSupport,
  info: ASSETS.navInfo,
  profile: ASSETS.navProfile,
  admin: ASSETS.navAdmin,
  logout: ASSETS.navLogout,
} as const;

const BURGER_ICON_ENTER = { opacity: 0, rotate: -45, scale: 0.8 };
const BURGER_ICON_REST = { opacity: 1, rotate: 0, scale: 1 };
const BURGER_ICON_EXIT = { opacity: 0, rotate: 45, scale: 0.8 };
const BURGER_ICON_EXIT_TRANSITION = { duration: 150, ease: EASE_OUT };

interface NavItem {
  href: string;
  label: string;
  icon: string;
}

interface CabinetHeaderProps {
  t: Translations["nav"];
  notificationsT: Translations["notifications"];
  commonT: Translations["common"];
  lang: Locale;
  isAdmin: boolean;
  maintenanceActive?: boolean;
  initialMuted: boolean;
}

export function CabinetHeader({
  t,
  notificationsT,
  commonT,
  lang,
  isAdmin,
  maintenanceActive = false,
  initialMuted,
}: CabinetHeaderProps) {
  const branding = useBranding();
  const pathname = usePathname();
  const router = useRouter();
  const isAdminRoute = isAdmin && (pathname === "/admin" || pathname.startsWith("/admin/"));
  const maintenanceLocked = maintenanceActive && !isAdminRoute;
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLElement>(null);
  const menuToggleRef = useRef<HTMLButtonElement>(null);
  const [logoutConfirmOpen, setLogoutConfirmOpen] = useState(false);
  const pendingLogoutFormRef = useRef<HTMLFormElement | null>(null);
  const guardedMiniApp = useTelegramMiniApp();
  const [detectedMiniApp, setDetectedMiniApp] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void loadTelegramWebApp().then((webApp) => {
      if (!cancelled) setDetectedMiniApp(hasTelegramMiniAppInitData(webApp));
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!maintenanceLocked || pathname === "/dashboard") return;
    router.replace("/dashboard");
  }, [maintenanceLocked, pathname, router]);

  const isTelegramMiniApp = guardedMiniApp || detectedMiniApp;

  useEffect(() => {
    if (!menuOpen || logoutConfirmOpen) return;
    function onPointerDown(e: PointerEvent) {
      const target = e.target as Node;
      if (menuRef.current?.contains(target) || menuToggleRef.current?.contains(target)) return;
      setMenuOpen(false);
    }
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [menuOpen, logoutConfirmOpen]);

  function requestLogout(form: HTMLFormElement | null) {
    pendingLogoutFormRef.current = form;
    setLogoutConfirmOpen(true);
  }

  function confirmLogout() {
    setLogoutConfirmOpen(false);
    pendingLogoutFormRef.current?.requestSubmit();
  }

  const items: NavItem[] = [
    { href: "/dashboard", label: t.home, icon: ICONS.home },
    { href: "/subscription", label: t.subscription, icon: ICONS.subscription },
    { href: "/balance", label: t.balance, icon: ICONS.balance },
    { href: "/referrals", label: t.referrals, icon: ICONS.referrals },
    { href: "/support", label: t.support, icon: ICONS.support },
    { href: "/info", label: t.info, icon: ICONS.info },
    { href: "/profile", label: t.profile, icon: ICONS.profile },
  ];

  const bottomNavItems: NavItem[] = [
    { href: "/dashboard", label: t.home, icon: ICONS.home },
    { href: "/subscription", label: t.subscription, icon: ICONS.subscription },
    { href: "/balance", label: t.balance, icon: ICONS.balance },
    { href: "/support", label: t.support, icon: ICONS.support },
    { href: "/profile", label: t.profile, icon: ICONS.profile },
  ];

  return (
    <>
      <header className="fixed top-0 left-0 right-0 z-50 border-b border-border/50 backdrop-blur-md bg-background/80">
        <div className="relative z-10 max-w-7xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-4">

          <Link href="/dashboard" prefetch={false} className="flex min-w-0 max-w-full items-center gap-2 hover:opacity-80 transition-opacity shrink-0">
            <BrandMark name={branding.name} logoUrl={branding.logoUrl} size={28} />
            <span className="max-w-[42vw] truncate text-sm font-semibold tracking-widest text-foreground sm:max-w-xs">
              {branding.name}
            </span>
          </Link>

          <nav className="hidden lg:flex items-center gap-0.5 text-sm text-muted-foreground min-w-0 overflow-x-auto scrollbar-hidden">
            {items.map(({ href, label, icon }) => {
              const active = pathname === href;
              return (
                <Link
                  key={href}
                  href={href}
                  prefetch={!maintenanceLocked && href !== "/dashboard" && href !== "/referrals"}
                  data-no-route-progress={maintenanceLocked ? "true" : undefined}
                  onClick={(event) => {
                    if (!maintenanceLocked || href === "/dashboard") return;
                    event.preventDefault();
                    router.replace("/dashboard");
                  }}
                  className={cn(
                    "flex items-center gap-1.5 px-2 py-1.5 rounded-lg whitespace-nowrap transition-colors",
                    active ? "text-foreground bg-muted" : "hover:text-foreground hover:bg-muted/60"
                  )}
                >
                  <NavIcon size={20} activeSize={22} active={active}>
                    <img src={icon} alt="" width={20} height={20} className="size-full theme-adaptive-icon" />
                  </NavIcon>
                  {label}
                </Link>
              );
            })}
            {isAdmin && (
              <>
                <span className="w-px h-5 bg-border mx-1.5 shrink-0" />
                <Link
                  href="/admin"
                  aria-label={t.admin}
                  title={t.admin}
                  className={cn(
                    "flex items-center justify-center w-9 h-9 rounded-lg shrink-0 text-accent-bright hover:opacity-75 active:opacity-60 transition-opacity duration-150",
                    pathname.startsWith("/admin") && "bg-accent/10"
                  )}
                >
                  <img src={ICONS.admin} alt="" width={20} height={20} className="theme-adaptive-icon" />
                </Link>
              </>
            )}
          </nav>

          <div className="flex items-center gap-1 shrink-0">
            <NotificationsBell t={notificationsT} lang={lang} initialMuted={initialMuted} />
            <div className="w-9 h-9 flex items-center justify-center">
              <LangSwitcher lang={lang} label={commonT.switch_language_label} />
            </div>
            {!isTelegramMiniApp && (
              <form action="/api/auth/logout" method="POST" className="hidden sm:block">
                <button
                  type="submit"
                  aria-label="Logout"
                  title="Logout"
                  onClick={(e) => {
                    e.preventDefault();
                    requestLogout(e.currentTarget.form);
                  }}
                  className="w-9 h-9 flex items-center justify-center hover:opacity-75 active:opacity-60 transition-opacity duration-150"
                >
                  <img src={ICONS.logout} alt="" width={22} height={22} className="theme-adaptive-icon" />
                </button>
              </form>
            )}
            <button
              ref={menuToggleRef}
              type="button"
              aria-label="Menu"
              onClick={() => setMenuOpen((v) => !v)}
              className="w-9 h-9 flex items-center justify-center lg:hidden text-foreground"
            >
              <Presence initial={false} mode="wait">
                <Reveal
                  as="span"
                  key={menuOpen ? "close" : "open"}
                  className="block"
                  from={BURGER_ICON_ENTER}
                  to={BURGER_ICON_REST}
                  exit={BURGER_ICON_EXIT}
                  transition={SELECTION_TRANSITION}
                  exitTransition={BURGER_ICON_EXIT_TRANSITION}
                >
                  {menuOpen ? <X size={22} /> : <Menu size={22} />}
                </Reveal>
              </Presence>
            </button>
          </div>
        </div>

        <MenuPresence>
          {menuOpen && (
            <MenuReveal
              key="mobile-menu"
              mode="curtain"
              className="relative z-0 origin-top overflow-hidden bg-background/70 backdrop-blur-md lg:hidden"
            >
            <nav
              ref={menuRef}
              className="relative z-10 border-t border-border/50 bg-background/75 px-4 py-3 flex flex-col gap-1 max-h-[calc(100vh-56px)] overflow-y-auto"
            >
            {items.map(({ href, label, icon }) => {
              const active = pathname === href;
              return (
                <Link
                  key={href}
                  href={href}
                  prefetch={!maintenanceLocked && href !== "/dashboard" && href !== "/referrals"}
                  data-no-route-progress={maintenanceLocked ? "true" : undefined}
                  onClick={(event) => {
                    setMenuOpen(false);
                    if (!maintenanceLocked || href === "/dashboard") return;
                    event.preventDefault();
                    router.replace("/dashboard");
                  }}
                  className={cn(
                    "flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm transition-colors",
                    active ? "text-foreground bg-muted" : "text-muted-foreground hover:text-foreground hover:bg-muted/60"
                  )}
                >
                  <NavIcon size={22} activeSize={24} active={active}>
                    <img src={icon} alt="" width={22} height={22} className="size-full theme-adaptive-icon" />
                  </NavIcon>
                  {label}
                </Link>
              );
            })}
            {isAdmin && (
              <Link
                href="/admin"
                onClick={() => setMenuOpen(false)}
                aria-label={t.admin}
                title={t.admin}
                className="flex items-center justify-center px-3 py-2.5 mt-1 border-t border-border/50 pt-3 text-accent-bright hover:opacity-75 active:opacity-60 transition-opacity duration-150"
              >
                <NavIcon size={22} activeSize={24} active={pathname.startsWith("/admin")}>
                  <img src={ICONS.admin} alt="" width={22} height={22} className="size-full theme-adaptive-icon" />
                </NavIcon>
              </Link>
            )}
            {!isTelegramMiniApp && (
              <form action="/api/auth/logout" method="POST" className="sm:hidden mt-1 border-t border-border/50 pt-2">
                <button
                  type="submit"
                  onClick={(e) => {
                    e.preventDefault();
                    requestLogout(e.currentTarget.form);
                  }}
                  className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm text-muted-foreground hover:text-accent-bright hover:bg-muted/60 transition-colors"
                >
                  <img src={ICONS.logout} alt="" width={22} height={22} className="theme-adaptive-icon" />
                  {commonT.logout}
                </button>
              </form>
            )}
            </nav>
            </MenuReveal>
          )}
        </MenuPresence>
      </header>

      <nav className="lg:hidden fixed bottom-3 left-2 right-2 z-40">
        <div className="grid grid-cols-5 gap-0.5 rounded-2xl border border-border/50 bg-background/95 backdrop-blur-md p-1.5 shadow-lg shadow-black/20">
          {bottomNavItems.map(({ href, label, icon }) => {
            const active = pathname === href;
            const className = cn(
              "relative flex min-w-0 w-full flex-col items-center gap-1 rounded-xl border border-transparent pt-0 pb-1 text-[11px] font-medium leading-none text-muted-foreground transition-colors",
              !active && "hover:text-foreground hover:bg-muted/40",
              active && "text-foreground",
              maintenanceLocked && "cursor-not-allowed opacity-40",
            );
            const content = (
              <>
                {active && (
                  <SharedHighlight
                    group="mobile-bottom-nav-active"
                    className="pointer-events-none absolute -inset-0.5 rounded-xl border border-accent-mid/50 bg-muted"
                  />
                )}
                <span className="relative z-10 flex">
                  <NavIcon size={22} activeSize={24} active={active}>
                    <img src={icon} alt="" width={22} height={22} className="size-full theme-adaptive-icon" />
                  </NavIcon>
                </span>
                <span className="relative z-10 block max-w-full truncate text-center">{label}</span>
              </>
            );
            return maintenanceLocked ? (
              <span key={href} aria-current={active ? "page" : undefined} aria-disabled="true" className={className}>
                {content}
              </span>
            ) : (
              <Link key={href} href={href} aria-current={active ? "page" : undefined} className={className}>
                {content}
              </Link>
            );
          })}
        </div>
      </nav>

      <ModalPresence>
        {logoutConfirmOpen && (
          <ConfirmModal
            heading={commonT.logout_confirm}
            confirmLabel={commonT.logout}
            cancelLabel={commonT.cancel_button}
            onConfirm={confirmLogout}
            onCancel={() => setLogoutConfirmOpen(false)}
          />
        )}
      </ModalPresence>
    </>
  );
}
