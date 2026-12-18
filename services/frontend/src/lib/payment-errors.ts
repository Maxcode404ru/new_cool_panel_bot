import { messageWithErrorNumber } from "./error-number.ts";

export const ACCOUNT_CHANGED_RETRY_DETAIL = "account_changed_retry";

export interface PaymentErrorMessages {
  payment_minimum_error: string;
  payment_maximum_error: string;
  payment_disabled_error: string;
  payment_configuration_error: string;
  payment_provider_error: string;
  payment_remnawave_error: string;
  payment_cooldown_error: string;
  payment_account_changed_error?: string;
  community_membership_unavailable?: string;
  gift_plan_not_public?: string;
}

export function isAccountChangedRetry(status: number, detail: unknown): boolean {
  return status === 409 && detail === ACCOUNT_CHANGED_RETRY_DETAIL;
}

export function paymentErrorMessage(
  status: number,
  detail: unknown,
  fallback: string,
  messages: PaymentErrorMessages,
  errorNumber?: unknown,
): string {
  const message = (() => {
    if (status === 429) return messages.payment_cooldown_error;
    if (isAccountChangedRetry(status, detail)) {
      return messages.payment_account_changed_error ?? fallback;
    }
    switch (detail) {
      case "payment_amount_below_minimum": return messages.payment_minimum_error;
      case "payment_amount_above_maximum": return messages.payment_maximum_error;
      case "payment_method_disabled":
      case "payment_provider_disabled": return messages.payment_disabled_error;
      case "moxin_not_configured":
      case "moxin_configuration_error":
      case "2328pay_not_configured":
      case "2328pay_configuration_error":
      case "cispay_not_configured":
      case "cispay_configuration_error":
      case "anore_not_configured":
      case "anore_configuration_error":
      case "rollypay_not_configured":
      case "rollypay_configuration_error": return messages.payment_configuration_error;
      case "payment_provider_error": return messages.payment_provider_error;
      case "remnawave_unavailable": return messages.payment_remnawave_error;
      case "community_membership_unavailable": return messages.community_membership_unavailable ?? fallback;
      case "gift_plan_not_public": return messages.gift_plan_not_public ?? fallback;
      default: return fallback;
    }
  })();
  return messageWithErrorNumber(message, errorNumber);
}
