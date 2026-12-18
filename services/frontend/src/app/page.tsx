import type { Metadata } from "next";
import type { ReactNode } from "react";
import Link from "next/link";
import {
  ChevronDown,
  Gauge,
  Laptop,
  Layers,
  LifeBuoy,
  Link2,
  Monitor,
  MonitorSmartphone,
  Send,
  ShieldCheck,
  Smartphone,
  Terminal,
  Tv,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { fetchPublicBranding } from "@/lib/api/branding";
import {
  fetchPublicFaq,
  fetchPublicInformationVisibility,
  fetchPublicPaymentMethods,
  fetchPublicPlans,
} from "@/lib/api";
import { DEFAULT_ADMIN_INFORMATION_VISIBILITY } from "@/lib/admin-settings-defaults";
import { buildPageMetadata } from "@/lib/seo";
import { absoluteSiteUrl, getSiteUrl } from "@/lib/site-url";
import { telegramBotUrl } from "@/lib/contact-links";
import { renderMarkdown } from "@/lib/markdown";
import { markdownToPlainText } from "@/lib/markdown-plain-text";
import { aggregatePlanLocationEntries } from "@/lib/public-plans";
import { resolveLandingFaq } from "@/lib/landing-faq";
import { PublicShell } from "@/components/public/public-shell";
import { LandingMarquee } from "@/components/public/landing-marquee";
import { LandingPricing, type LandingPricingLabels } from "@/components/public/landing-pricing";
import { LandingFaq, type LandingFaqViewItem } from "@/components/public/landing-faq";
import { PaymentMethodsRow } from "@/components/public/payment-methods-row";
import { JsonLd } from "@/components/public/json-ld";
import { buttonVariants } from "@/components/ui/button-variants";

function fillTemplate(template: string, values: Record<string, string>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) => values[key] ?? match);
}

function SectionEyebrow({ children }: { children: ReactNode }) {
  return (
    <p className="font-mono text-[11px] uppercase tracking-[0.09em] text-muted-foreground">
      <span className="text-accent-bright">// </span>
      {children}
    </p>
  );
}

function LandingCut() {
  return (
    <div aria-hidden="true" className="pointer-events-none relative z-[2] -mt-px h-[11px]">
      <svg viewBox="0 0 180 11" className="mx-auto block h-[11px] w-[180px]">
        <path
          d="M0 5H20L34 10l14-5h84l14 5 14-5h20"
          style={{ fill: "var(--color-background)", stroke: "var(--color-border)" }}
        />
        <path d="M48 5h84" strokeWidth={2} style={{ stroke: "var(--color-accent-bright)" }} />
      </svg>
    </div>
  );
}

const MAIN_FEATURES: Array<{ key: "speed" | "reliability" | "devices"; Icon: LucideIcon }> = [
  { key: "speed", Icon: Gauge },
  { key: "reliability", Icon: ShieldCheck },
  { key: "devices", Icon: MonitorSmartphone },
];

const EXTRA_FEATURES: Array<{ key: "payment" | "telegram" | "support"; Icon: LucideIcon }> = [
  { key: "payment", Icon: Wallet },
  { key: "telegram", Icon: Send },
  { key: "support", Icon: LifeBuoy },
];

const PLATFORMS: Array<{ key: "ios" | "android" | "windows" | "macos" | "linux" | "tv"; Icon: LucideIcon }> = [
  { key: "ios", Icon: Smartphone },
  { key: "android", Icon: Smartphone },
  { key: "windows", Icon: Monitor },
  { key: "macos", Icon: Laptop },
  { key: "linux", Icon: Terminal },
  { key: "tv", Icon: Tv },
];

const STEP_ICONS: LucideIcon[] = [Layers, Wallet, Link2];

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).public_site.home;
  const branding = await fetchPublicBranding();
  const metadata = buildPageMetadata({
    title: t.meta_title,
    description: t.meta_description,
    path: "/",
    lang,
    siteName: branding.name,
    imageUrl: branding.logo_url,
  });
  return {
    ...metadata,
    title: { absolute: `${t.meta_title} — ${branding.name}` },
  };
}

export default async function HomePage() {
  const lang = await getRequestLocale();
  const translations = getTranslations(lang);
  const t = translations.public_site.home;
  const pricingT = translations.public_site.pricing;
  const branding = await fetchPublicBranding();
  const [plans, faq, visibility, paymentMethods] = await Promise.all([
    fetchPublicPlans(lang).catch(() => null),
    fetchPublicFaq(lang).catch(() => null),
    fetchPublicInformationVisibility().catch(() => DEFAULT_ADMIN_INFORMATION_VISIBILITY),
    fetchPublicPaymentMethods().catch(() => []),
  ]);

  const catalog = plans ?? [];
  const locations = aggregatePlanLocationEntries(catalog);
  const fallbackFaq = t.faq.items.map((item, index) => ({
    id: `fallback-${index}`,
    question: fillTemplate(item.question, { name: branding.name }),
    answer: fillTemplate(item.answer, { name: branding.name }),
  }));
  const landingFaq = visibility.faq
    ? resolveLandingFaq({
      backendItems: faq,
      fallbackItems: fallbackFaq,
      plans: catalog,
      lang,
      deviceAnswerCopy: t.faq.device_answer,
    })
    : [];
  const faqView: LandingFaqViewItem[] = landingFaq.map((item) => ({
    id: item.id,
    question: item.question,
    answerHtml: renderMarkdown(item.answer),
  }));
  const pricingLabels: LandingPricingLabels = {
    periodAria: t.pricing.period_aria,
    plansAria: t.pricing.plans_aria,
    perPeriod: t.pricing.per_period,
    choosePlan: t.pricing.choose_plan,
    planIndex: t.pricing.plan_index,
    prev: t.pricing.prev,
    next: t.pricing.next,
    traffic: pricingT.traffic,
    devices: pricingT.devices,
    locations: pricingT.locations,
    unlimited: pricingT.unlimited,
    discount: pricingT.discount,
    trial: pricingT.trial,
    daily: pricingT.daily,
    planTypes: t.pricing.plan_types,
    planDescriptions: t.pricing.plan_descriptions,
  };

  const botUrl = telegramBotUrl();
  const organization = {
    "@context": "https://schema.org",
    "@type": "Organization",
    name: branding.name,
    url: getSiteUrl(),
    ...(botUrl ? { sameAs: [botUrl] } : {}),
    ...(branding.logo_url ? { logo: absoluteSiteUrl(branding.logo_url) } : {}),
  };
  const website = {
    "@context": "https://schema.org",
    "@type": "WebSite",
    name: branding.name,
    url: getSiteUrl(),
    inLanguage: lang,
  };
  const faqSchema = faqView.length > 0
    ? {
      "@context": "https://schema.org",
      "@type": "FAQPage",
      mainEntity: landingFaq.map((item) => ({
        "@type": "Question",
        name: item.question,
        acceptedAnswer: {
          "@type": "Answer",
          text: markdownToPlainText(item.answer),
        },
      })),
    }
    : null;

  return (
    <PublicShell paymentMethods={paymentMethods}>
      <JsonLd data={faqSchema ? [organization, website, faqSchema] : [organization, website]} />

      <section className="relative isolate overflow-hidden">
        <div className="mx-auto flex min-h-[560px] w-full max-w-6xl flex-col items-center justify-center gap-6 px-4 py-16 text-center sm:px-6 sm:py-24 lg:py-28">
          <h1 className="max-w-5xl text-balance text-4xl font-extrabold leading-[0.99] tracking-[-0.05em] sm:text-6xl lg:text-[5.5rem]">
            {t.hero.title_line1}
            <span className="mt-1 block text-accent-bright">{t.hero.title_line2}</span>
          </h1>

          <div className="w-full">
            <LandingMarquee locations={locations} ariaLabel={t.hero.locations_aria} />
          </div>

          <div className="flex w-full flex-col justify-center gap-3 sm:w-auto sm:flex-row">
            <Link
              href="/login"
              className={buttonVariants({ variant: "primary", size: "lg", className: "min-w-[215px]" })}
            >
              {t.hero.primary_cta}
            </Link>
            <a
              href="#pricing"
              className={buttonVariants({ variant: "secondary", size: "lg", className: "min-w-[215px]" })}
            >
              {t.hero.secondary_cta}
            </a>
          </div>

          <a
            href="#features"
            aria-label={t.hero.more}
            title={t.hero.more}
            className="mt-1 inline-flex h-10 w-10 items-center justify-center rounded-lg text-muted-foreground transition-[transform,color] duration-200 hover:translate-y-0.5 hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background motion-reduce:hover:translate-y-0"
          >
            <ChevronDown size={30} strokeWidth={1.5} aria-hidden="true" />
          </a>
        </div>
      </section>

      <LandingCut />

      <section id="features" className="border-b border-border/60 py-16 sm:py-20">
        <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
          <div className="mx-auto max-w-2xl text-center">
            <h2 className="text-3xl font-extrabold tracking-[-0.03em] sm:text-4xl">
              {fillTemplate(t.features.title, { name: branding.name })}
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-muted-foreground sm:text-base">
              {t.features.subtitle}
            </p>
          </div>

          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {MAIN_FEATURES.map(({ key, Icon }) => {
              const item = t.features.main[key];
              return (
                <article key={key} className="flex items-start gap-4 rounded-lg border border-border bg-muted/40 p-5">
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-lg border border-border bg-background text-accent-bright">
                    <Icon size={24} strokeWidth={1.65} aria-hidden="true" />
                  </div>
                  <div className="min-w-0">
                    <h3 className="text-base font-semibold tracking-tight">{item.title}</h3>
                    <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{item.description}</p>
                  </div>
                </article>
              );
            })}
          </div>

          <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {EXTRA_FEATURES.map(({ key, Icon }) => {
              const item = t.features.extra[key];
              return (
                <article key={key} className="flex items-start gap-4 rounded-lg border border-border bg-muted/40 p-5">
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-lg border border-border bg-background text-accent-bright">
                    <Icon size={24} strokeWidth={1.65} aria-hidden="true" />
                  </div>
                  <div className="min-w-0">
                    <h3 className="text-base font-semibold tracking-tight">{item.title}</h3>
                    <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{item.description}</p>
                  </div>
                </article>
              );
            })}
          </div>
        </div>
      </section>

      <section id="devices" className="border-b border-border/60 py-16 sm:py-20">
        <div className="mx-auto grid w-full max-w-6xl gap-10 px-4 sm:px-6 lg:grid-cols-[1fr_1.15fr] lg:items-center lg:gap-16">
          <div>
            <SectionEyebrow>{t.platforms.eyebrow}</SectionEyebrow>
            <h2 className="mt-3 text-3xl font-extrabold tracking-[-0.03em] sm:text-4xl lg:text-5xl">
              <span className="block">{t.platforms.title_line1}</span>
              <span className="block">{t.platforms.title_line2}</span>
            </h2>
            <p className="mt-4 max-w-md text-sm leading-relaxed text-muted-foreground sm:text-base">
              {t.platforms.description}
            </p>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            {PLATFORMS.map(({ key, Icon }) => (
              <div
                key={key}
                className="flex min-h-[100px] flex-col items-center justify-center gap-2 rounded-lg border border-border bg-muted/40 p-4 text-center"
              >
                <Icon size={30} strokeWidth={1.5} className="text-foreground" aria-hidden="true" />
                <span className="font-mono text-[10px] uppercase tracking-[0.08em] text-muted-foreground">
                  {t.platforms.items[key]}
                </span>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section id="connect" className="border-b border-border/60 py-16 sm:py-20">
        <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
          <div className="mx-auto max-w-2xl text-center">
            <SectionEyebrow>{t.connect.eyebrow}</SectionEyebrow>
            <h2 className="mt-3 text-3xl font-extrabold tracking-[-0.03em] sm:text-4xl">
              {t.connect.title}
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-muted-foreground sm:text-base">
              {t.connect.subtitle}
            </p>
          </div>

          <ol className="mt-10 grid gap-4 lg:grid-cols-3">
            {t.connect.steps.map((step, index) => {
              const Icon = STEP_ICONS[index] ?? Layers;
              return (
                <li
                  key={step.title}
                  className="relative overflow-hidden rounded-lg border border-border bg-muted/40 p-6 sm:p-7"
                >
                  <span aria-hidden="true" className="absolute left-0 top-0 h-0.5 w-14 bg-accent-bright" />
                  <div className="mb-6 flex items-center justify-between gap-4 text-accent-bright">
                    <span className="font-mono text-3xl font-semibold tracking-[-0.06em] sm:text-4xl">
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <Icon size={24} strokeWidth={1.5} aria-hidden="true" />
                  </div>
                  <h3 className="text-xl font-semibold tracking-tight sm:text-2xl">{step.title}</h3>
                  <p className="mt-2.5 max-w-xs text-sm leading-relaxed text-muted-foreground">
                    {step.description}
                  </p>
                </li>
              );
            })}
          </ol>

          {paymentMethods.length > 0 && (
            <div className="mt-8 flex flex-col items-center gap-3">
              <p className="font-mono text-[11px] uppercase tracking-[0.09em] text-muted-foreground">
                {t.connect.payments_label}
              </p>
              <PaymentMethodsRow methods={paymentMethods} lang={lang} />
            </div>
          )}
        </div>
      </section>

      <section id="pricing" className="border-b border-border/60 py-16 sm:py-20">
        <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
          <div className="mx-auto max-w-2xl text-center">
            <SectionEyebrow>{t.pricing.eyebrow}</SectionEyebrow>
            <h2 className="mt-3 text-3xl font-extrabold tracking-[-0.03em] sm:text-4xl">
              {t.pricing.title}
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-muted-foreground sm:text-base">
              {t.pricing.subtitle}
            </p>
          </div>

          {plans === null || catalog.length === 0 ? (
            <p className="mt-10 text-center text-sm text-muted-foreground">
              {plans === null ? t.pricing.unavailable : t.pricing.empty}
            </p>
          ) : (
            <LandingPricing plans={catalog} lang={lang} labels={pricingLabels} />
          )}
        </div>
      </section>

      {visibility.faq && (
        <section id="faq" className="border-b border-border/60 py-16 sm:py-20">
          <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
            <div className="mx-auto max-w-2xl text-center">
              <SectionEyebrow>{t.faq.eyebrow}</SectionEyebrow>
              <h2 className="mt-3 text-3xl font-extrabold tracking-[-0.03em] sm:text-4xl">
                {t.faq.title}
              </h2>
              <p className="mt-3 text-sm leading-relaxed text-muted-foreground sm:text-base">
                {t.faq.subtitle}
              </p>
            </div>

            {faqView.length > 0 ? (
              <LandingFaq items={faqView} />
            ) : (
              <p className="mt-10 text-center text-sm text-muted-foreground">{t.faq.unavailable}</p>
            )}
          </div>
        </section>
      )}

      <section
        className="relative isolate overflow-hidden py-16 text-center sm:py-24"
        style={{
          background: "radial-gradient(ellipse at 50% 100%, color-mix(in srgb, var(--color-accent) 28%, transparent) 0%, transparent 58%)",
        }}
      >
        <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
          <SectionEyebrow>{fillTemplate(t.cta.eyebrow, { name: branding.name })}</SectionEyebrow>
          <h2 className="mx-auto mt-3 max-w-3xl text-3xl font-extrabold tracking-[-0.03em] sm:text-4xl lg:text-5xl">
            <span className="block">{t.cta.title_line1}</span>
            <span className="block">{t.cta.title_line2}</span>
          </h2>
          <p className="mx-auto mt-4 max-w-xl text-sm leading-relaxed text-muted-foreground sm:text-base">
            {t.cta.subtitle}
          </p>
          <div className="mt-7 flex flex-col justify-center gap-3 sm:flex-row">
            <Link
              href="/login"
              className={buttonVariants({ variant: "primary", size: "lg", className: "min-w-[215px]" })}
            >
              {t.cta.primary}
            </Link>
            <a
              href="#pricing"
              className={buttonVariants({ variant: "secondary", size: "lg", className: "min-w-[215px]" })}
            >
              {t.cta.secondary}
            </a>
          </div>
        </div>
      </section>
    </PublicShell>
  );
}
