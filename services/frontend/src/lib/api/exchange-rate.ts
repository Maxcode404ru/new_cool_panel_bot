import { backendFetch, BackendError } from "./client";

export interface ExchangeRate {
  usd_rub_rate: string;
  updated_at: string;
}

// GET /exchange-rate (InternalOrCabinetAuth)
export async function fetchExchangeRate(token: string): Promise<ExchangeRate> {
  const res = await backendFetch("/exchange-rate", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch exchange rate");
  }
  return res.json();
}
