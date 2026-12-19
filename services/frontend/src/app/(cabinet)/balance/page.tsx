import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import {
  fetchBalanceHistory,
  fetchMe,
  fetchSubscription,
  fetchBalancePaymentMethods,
  fetchExchangeRate,
  fetchTelegramCommunityOfferStatus,
} from "@/lib/api";
import { handleAuthorizationError, handleOptionalCabinetSectionError } from "@/lib/auth-guard";
import { TopupCard } from "@/components/cabinet/balance/topup-card";
import { PromoActivateCard } from "@/components/cabinet/balance/promo-activate-card";
import { HistoryList } from "@/components/cabinet/balance/history-list";
import { Card } from "@/components/ui/card";

const PAGE_SIZE = 10;

function parsePage(raw: string | undefined): number {
  const parsed = Math.floor(Number(raw));
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 1;
}

interface BalancePageProps {
  searchParams: Promise<{ page?: string; topup?: string; new_payment?: string }>;
}

export default async function BalancePage({ searchParams: searchParamsPromise }: BalancePageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).balance;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const searchParams = await searchParamsPromise;
  const page = parsePage(searchParams.page);
  const topupValue = Number(searchParams.topup);
  const initialAmount = Number.isFinite(topupValue) && topupValue > 0 ? topupValue.toFixed(2) : undefined;
  const [history, profile, subscription, paymentMethods, exchangeRate, communityOffer] = await Promise.all([
    fetchBalanceHistory(token, page, PAGE_SIZE).catch(handleAuthorizationError),
    fetchMe(token, lang).catch(handleAuthorizationError),
    fetchSubscription(token, lang).catch(handleOptionalCabinetSectionError),
    fetchBalancePaymentMethods(token).catch(handleAuthorizationError),
    fetchExchangeRate(token).catch(() => null),
    fetchTelegramCommunityOfferStatus(token).catch(async (err) => {
      await handleAuthorizationError(err);
      return null;
    }),
  ]);
  const usdRubRate = exchangeRate?.usd_rub_rate ?? null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.page_title}</h1>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 items-stretch">
        <TopupCard
          balance={profile?.balance ?? "0.00"}
          subscription={subscription}
          paymentMethods={paymentMethods}
          t={t}
          lang={lang}
          usdRubRate={usdRubRate}
          initialAmount={initialAmount}
          autoOpen={searchParams.new_payment === "1"}
        />
        <PromoActivateCard
          t={getTranslations(lang).promo_activate}
          lang={lang}
          communityOffer={communityOffer}
          telegramId={profile?.telegram_id ?? null}
        />
      </div>

      {history ? (
        <HistoryList items={history.items} total={history.total} page={history.page} pageSize={history.page_size} t={t} lang={lang} />
      ) : (
        <Card>
          <h2 className="text-base font-semibold mb-4">{t.history_heading}</h2>
          <p className="text-sm text-muted-foreground text-center py-6">{t.history_unavailable}</p>
        </Card>
      )}
    </div>
  );
}
