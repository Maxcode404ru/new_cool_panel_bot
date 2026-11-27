import { createElement } from "react";
import { Send } from "lucide-react";
import type { CabinetTelegramCommunityOfferStatus } from "../../../lib/api";
import type { Translations } from "../../../lib/i18n";
import { communityFreePlanNotice } from "../../../lib/promo-offer.ts";

type CommunityOfferNoticeTranslations = Pick<
  Translations["promo_activate"],
  | "telegram_hint_prefix"
  | "community_free_plan_offer"
  | "community_free_plan_available"
  | "community_free_plan_claimed"
  | "community_free_plan_not_eligible"
>;

interface CommunityOfferNoticeProps {
  t: CommunityOfferNoticeTranslations;
  communityOffer: CabinetTelegramCommunityOfferStatus | null;
  telegramId: number | null;
}

export function CommunityOfferNotice({ t, communityOffer, telegramId }: CommunityOfferNoticeProps) {
  const community = (() => {
    const name = communityOffer?.enabled ? communityOffer.community_name?.trim() : null;
    const candidate = communityOffer?.join_url;
    if (!name || !candidate) return null;
    try {
      const url = new URL(candidate);
      return url.protocol === "https:" ? { name, url: url.toString() } : null;
    } catch {
      return null;
    }
  })();
  const freePlan = communityFreePlanNotice(communityOffer, telegramId);
  const freePlanText = freePlan
    ? {
        offer: t.community_free_plan_offer,
        available: t.community_free_plan_available,
        claimed: t.community_free_plan_claimed,
        not_eligible: t.community_free_plan_not_eligible,
      }[freePlan.state].replace("{days}", String(freePlan.days))
    : null;

  if (!community) return null;

  return createElement(
    "div",
    { className: "mt-auto pt-4" },
    createElement(
      "div",
      { className: "flex items-start gap-2.5 rounded-lg border border-accent/30 bg-accent/10 px-3 py-2.5 text-xs" },
      createElement(Send, { size: 16, className: "shrink-0 mt-0.5 text-accent-bright" }),
      createElement(
        "div",
        { className: "space-y-1" },
        createElement(
          "p",
          { className: "text-foreground" },
          t.telegram_hint_prefix,
          " ",
          createElement(
            "a",
            {
              href: community.url,
              target: "_blank",
              rel: "noopener noreferrer",
              className: "text-accent-bright hover:opacity-80 underline font-medium",
            },
            community.name,
          ),
        ),
        freePlanText && createElement("p", { className: "text-muted-foreground" }, freePlanText),
      ),
    ),
  );
}
