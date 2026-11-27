import type {
  AdminInformationVisibility,
  AdminMaintenanceSettings,
  AdminNotificationSettings,
  AdminRateLimitSettings,
  AdminS3Settings,
  AdminTelegramSettings,
  AdminTurnstileSettings,
  AdminUpdateRepository,
  AdminUpdateSettings,
} from "@/lib/api";

export const DEFAULT_ADMIN_NOTIFICATION_SETTINGS: AdminNotificationSettings = {
  notification_chat: null,
  error_chat: null,
  timezone: "Europe/Moscow",
  events: {
    startup: true,
    subscription_purchase: true,
    subscription_renewal: true,
    trial_activated: true,
    balance_topup: true,
    ticket_created: true,
    ticket_followup: true,
    ticket_sla: true,
    payment_failed: true,
  },
  ticket: {
    main_chat: null,
    category_chats: {},
    followup_delay_minutes: 10,
    sla_enabled: true,
    sla_hours: 24,
  },
  updated_at: null,
  sender_bot: {
    mode: "technical",
    username: null,
  },
};

const DEFAULT_UPDATE_REPOSITORIES: AdminUpdateRepository[] = [
  { service: "frontend", repository: "MXLXTXFF/ttxvpn-frontend", branch: "main", enabled: true, check_interval_hours: 24, last_checked_at: null, last_release_tag: null, last_release_url: null, latest_release_tag: null, latest_release_url: null, update_available: false, update_command: "cd /opt/ttxvpn-frontend && git pull --ff-only && docker compose up -d --build" },
  { service: "backend", repository: "MXLXTXFF/ttxvpn-backend", branch: "main", enabled: true, check_interval_hours: 24, last_checked_at: null, last_release_tag: null, last_release_url: null, latest_release_tag: null, latest_release_url: null, update_available: false, update_command: "cd /opt/ttxvpn-backend && git pull --ff-only && docker compose up -d --build" },
  { service: "bot", repository: "MXLXTXFF/ttxvpn-bot", branch: "main", enabled: true, check_interval_hours: 24, last_checked_at: null, last_release_tag: null, last_release_url: null, latest_release_tag: null, latest_release_url: null, update_available: false, update_command: "cd /opt/ttxvpn-bot && git pull --ff-only && docker compose up -d --build" },
];

export const DEFAULT_ADMIN_UPDATE_SETTINGS: AdminUpdateSettings = {
  current_versions: { frontend: "1.2.0", backend: null, bot: null },
  repositories: DEFAULT_UPDATE_REPOSITORIES,
  updated_at: null,
  github_api_token_configured: false,
};

export const DEFAULT_ADMIN_TELEGRAM_SETTINGS: AdminTelegramSettings = {
  main_bot_configured: false,
  main_bot_username: null,
  technical_bot_configured: false,
  technical_bot_username: null,
  custom_bot_api_enabled: false,
  custom_bot_api_url: null,
  custom_bot_api_credentials_configured: false,
  status: "unconfigured",
};

export const DEFAULT_ADMIN_S3_SETTINGS: AdminS3Settings = {
  enabled: false,
  url: null,
  bucket: null,
  bucket_dir: "ttxvpn-backup",
  region: "us-east-1",
  access_configured: false,
  secret_configured: false,
  backup_password_configured: false,
  status: "disabled",
  updated_at: null,
};

export const DEFAULT_ADMIN_MAINTENANCE_SETTINGS: AdminMaintenanceSettings = {
  mode: "off",
  enabled: false,
  message_ru: "Ведутся технические работы. Пожалуйста, попробуйте позже.",
  message_en: "Technical maintenance is in progress. Please try again later.",
  ends_at: null,
  updated_at: null,
};

export const DEFAULT_ADMIN_TURNSTILE_SETTINGS: AdminTurnstileSettings = {
  mode: "disabled",
  scope: "user_interface",
  cooldown_minutes: 10,
  site_key: null,
  telegram_mini_app_enabled: false,
  secret_key_configured: false,
  status: "disabled",
  updated_at: null,
};

export function cloneTurnstileSettings(
  settings: AdminTurnstileSettings | null | undefined,
): AdminTurnstileSettings {
  return { ...DEFAULT_ADMIN_TURNSTILE_SETTINGS, ...(settings ?? {}) };
}

export function cloneMaintenanceSettings(
  settings: AdminMaintenanceSettings | null | undefined
): AdminMaintenanceSettings {
  return { ...DEFAULT_ADMIN_MAINTENANCE_SETTINGS, ...(settings ?? {}) };
}

export const DEFAULT_ADMIN_RATE_LIMIT_SETTINGS: AdminRateLimitSettings = {
  enabled: true,
  global: { window_seconds: 60, requests: 120, burst: 30 },
  rules: [
    { key: "public", enabled: true, identity: "ip", window_seconds: 60, requests: 1280, burst: 320, client_types: "both" },
    { key: "auth", enabled: true, identity: "ip", window_seconds: 60, requests: 320, burst: 128, client_types: "both" },
    { key: "telegram_login", enabled: true, identity: "ip", window_seconds: 600, requests: 320, burst: 128, client_types: "frontend" },
    { key: "cabinet_read", enabled: true, identity: "user", window_seconds: 60, requests: 180, burst: 30, client_types: "frontend" },
    { key: "cabinet_write", enabled: true, identity: "user", window_seconds: 60, requests: 60, burst: 15, client_types: "frontend" },
    { key: "payments", enabled: true, identity: "user", window_seconds: 3600, requests: 10, burst: 3, client_types: "both" },
    { key: "promotions", enabled: true, identity: "user", window_seconds: 60, requests: 5, burst: 2, client_types: "both" },
    { key: "referrals", enabled: true, identity: "user", window_seconds: 3600, requests: 3, burst: 1, client_types: "both" },
    { key: "support", enabled: true, identity: "user", window_seconds: 60, requests: 20, burst: 5, client_types: "both" },
    { key: "admin", enabled: true, identity: "user", window_seconds: 60, requests: 240, burst: 40, client_types: "frontend" },
    { key: "sse", enabled: true, identity: "user", window_seconds: 60, requests: 12, burst: 4, client_types: "both" },
  ],
  updated_at: null,
};

export const DEFAULT_ADMIN_INFORMATION_VISIBILITY: AdminInformationVisibility = {
  news: true,
  faq: true,
  documents: true,
  updated_at: null,
};

export function cloneInformationVisibility(
  visibility: AdminInformationVisibility | null | undefined
): AdminInformationVisibility {
  return { ...DEFAULT_ADMIN_INFORMATION_VISIBILITY, ...(visibility ?? {}) };
}

export function cloneNotificationSettings(
  settings: AdminNotificationSettings | null | undefined
): AdminNotificationSettings {
  const source = settings ?? DEFAULT_ADMIN_NOTIFICATION_SETTINGS;
  return {
    ...source,
    sender_bot: {
      mode: "technical",
      username: source.sender_bot?.username ?? null,
    },
    events: { ...DEFAULT_ADMIN_NOTIFICATION_SETTINGS.events, ...source.events },
    ticket: {
      ...DEFAULT_ADMIN_NOTIFICATION_SETTINGS.ticket,
      ...source.ticket,
      category_chats: { ...source.ticket?.category_chats },
    },
  };
}

export function cloneUpdateSettings(
  settings: AdminUpdateSettings | null | undefined,
  frontendVersion: string
): AdminUpdateSettings {
  const source = settings ?? DEFAULT_ADMIN_UPDATE_SETTINGS;
  return {
    ...source,
    current_versions: { ...source.current_versions, frontend: frontendVersion },
    repositories: source.repositories.map((repository) => ({ ...repository })),
  };
}

export function cloneTelegramSettings(
  settings: AdminTelegramSettings | null | undefined,
): AdminTelegramSettings {
  return { ...DEFAULT_ADMIN_TELEGRAM_SETTINGS, ...(settings ?? {}) };
}

export function cloneS3Settings(
  settings: AdminS3Settings | null | undefined,
): AdminS3Settings {
  return { ...DEFAULT_ADMIN_S3_SETTINGS, ...(settings ?? {}) };
}

export function cloneRateLimitSettings(
  settings: AdminRateLimitSettings | null | undefined
): AdminRateLimitSettings {
  const source = settings ?? DEFAULT_ADMIN_RATE_LIMIT_SETTINGS;
  const byKey = new Map((source.rules ?? []).map((rule) => [rule.key, rule]));
  return {
    ...source,
    global: { ...DEFAULT_ADMIN_RATE_LIMIT_SETTINGS.global, ...source.global },
    rules: DEFAULT_ADMIN_RATE_LIMIT_SETTINGS.rules.map((defaultRule) => {
      const current = byKey.get(defaultRule.key);
      return {
        ...defaultRule,
        ...(current ?? {}),
        identity: current?.identity ?? defaultRule.identity,
      };
    }),
  };
}
