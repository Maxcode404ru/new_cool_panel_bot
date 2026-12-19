"use client";

import { useRouter } from "next/navigation";
import { IconsaxCopy } from "@/components/ui/iconsax-link-icons";
import type { Translations } from "@/lib/i18n";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { ASSETS } from "@/lib/assets";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import { CopyOutline } from "@/components/ui/copy-outline";

interface ReferralStatCardProps {
  label: string;
  value: string;
  subValue?: string;
  referralCode: string | null;
  t: Translations["dashboard"];
  maintenanceLocked: boolean;
}

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL ?? "https://vpn.twentur.com";

export function ReferralStatCard({ label, value, subValue, referralCode, t, maintenanceLocked }: ReferralStatCardProps) {
  const router = useRouter();
  const { copied, showCopied } = useCopyFeedback();

  async function copyLink() {
    if (maintenanceLocked || !referralCode) return;
    await navigator.clipboard.writeText(`${SITE_URL}/r/${referralCode}`);
    showCopied();
  }

  return (
    <Card>
      <div className="mb-4 flex items-center gap-2.5 text-sm text-foreground">
        <img src={ASSETS.navReferrals} alt="" width={20} height={20} className="h-5 w-5 shrink-0 object-contain theme-adaptive-icon" />
        {label}
      </div>
      <div className="flex items-baseline gap-2 mb-4">
        <span className="text-3xl font-bold text-accent-bright">{value}</span>
        {subValue && <span className="text-xs text-muted-foreground">{subValue}</span>}
      </div>
      <div className="flex flex-col sm:flex-row gap-2">
        <button
          type="button"
          onClick={copyLink}
          disabled={maintenanceLocked || !referralCode}
          className={buttonVariants({
            variant: "secondary",
            size: "sm",
            className: `flex-1 whitespace-nowrap disabled:opacity-40 ${
              copied
                ? "copy-outline border-transparent hover:border-transparent hover:bg-transparent"
                : ""
            }`,
          })}
        >
          {copied && <CopyOutline />}
          <IconsaxCopy size={16} />
          {copied ? t.referrals_copied_button : t.referrals_copy_button}
        </button>
        <button
          type="button"
          onClick={() => router.push("/referrals")}
          disabled={maintenanceLocked}
          className={buttonVariants({ variant: "primary", size: "sm", className: "flex-1" })}
        >
          {t.referrals_stats_button}
        </button>
      </div>
    </Card>
  );
}
