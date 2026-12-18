import { backupJsonProxy } from "@/lib/admin-backups-proxy";

export const dynamic = "force-dynamic";

const FIELDS = [
  "database_time",
  "local_retention_days",
  "compression_level",
  "telegram_notify",
  "telegram_send_file",
  "telegram_target",
  "pitr_storage_id",
  "password",
];

export const GET = (request: Request) => backupJsonProxy(request, "GET", "/settings");

export const PATCH = (request: Request) => backupJsonProxy(request, "PATCH", "/settings", FIELDS);
