"use client";

import { useEffect, useState } from "react";
import { CreditCard } from "lucide-react";
import { PaymentProviderCard } from "@/components/cabinet/admin/payment-providers/payment-provider-card";
import { AdminSectionSidebar, type AdminSectionSidebarItem } from "@/components/cabinet/admin/admin-section-sidebar";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";
import { Card } from "@/components/ui/card";
import { PanelSlot } from "@/components/ui/panel-slot";
import { ADMIN_PAYMENT_PROVIDERS, isAdminPaymentProvider, type AdminPaymentProviderName } from "@/lib/admin-payment-provider-types";
import type { AdminPaymentProvider } from "@/lib/api/admin-payment-providers";
import type { Translations } from "@/lib/i18n";

interface PaymentProvidersPanelProps {
  initialProviders: AdminPaymentProvider[] | null;
  initialProvider: AdminPaymentProviderName;
  t: Translations["admin_payment_providers"];
}

function providerLabel(provider: AdminPaymentProviderName, t: Translations["admin_payment_providers"]): string {
  return t[`provider_${provider}` as keyof Translations["admin_payment_providers"]] as string;
}

export function PaymentProvidersPanel({ initialProviders, initialProvider, t }: PaymentProvidersPanelProps) {
  const [providers, setProviders] = useState(initialProviders);
  const [activeProvider, setActiveProvider] = useState(initialProvider);

  useEffect(() => {
    function handlePopState() {
      const candidate = new URLSearchParams(window.location.search).get("section");
      setActiveProvider(
        candidate && isAdminPaymentProvider(candidate) && providers?.some((item) => item.provider === candidate)
          ? candidate
          : providers?.[0]?.provider ?? ADMIN_PAYMENT_PROVIDERS[0],
      );
    }

    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [providers]);

  function selectProvider(next: AdminPaymentProviderName) {
    if (next === activeProvider) return;
    const url = new URL(window.location.href);
    url.searchParams.set("section", next);
    window.history.pushState(window.history.state, "", `${url.pathname}?${url.searchParams.toString()}${url.hash}`);
    setActiveProvider(next);
  }

  if (!providers) {
    return (
      <Card>
        <p className="text-sm text-muted-foreground">{t.fetch_error}</p>
      </Card>
    );
  }

  const items: AdminSectionSidebarItem[] = providers.map(({ provider }) => ({
    href: `/admin/commerce/payment-providers?section=${provider}`,
    label: providerLabel(provider, t),
    icon: "credit-card",
    active: activeProvider === provider,
  }));

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex items-start gap-3">
          <CreditCard size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h2 className="text-base font-semibold">{t.heading}</h2>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.section_description}</p>
          </div>
        </div>
      </Card>
      <div className="flex flex-col lg:flex-row items-start gap-6">
        <AdminSectionSidebar
          items={items}
          ariaLabel={t.sidebar_aria_label}
          onNavigate={(href) => {
            const candidate = new URL(href, window.location.origin).searchParams.get("section");
            if (candidate && isAdminPaymentProvider(candidate) && providers.some((item) => item.provider === candidate)) {
              selectProvider(candidate);
            }
          }}
        />
        <div className="relative min-w-0 w-full flex-1">
          {providers.map((provider) => (
            <PanelSlot key={provider.provider} active={activeProvider === provider.provider}>
              <Can
                permission="admin.commerce.payment_providers.manage"
                fallback={<Card><p className="text-sm text-muted-foreground">{t.permission_denied}</p></Card>}
              >
                <PaymentProviderCard
                  provider={provider}
                  t={t}
                  onUpdate={(updated) => setProviders((current) => current?.map((item) => item.provider === updated.provider ? updated : item) ?? null)}
                />
              </Can>
            </PanelSlot>
          ))}
        </div>
      </div>
    </div>
  );
}
