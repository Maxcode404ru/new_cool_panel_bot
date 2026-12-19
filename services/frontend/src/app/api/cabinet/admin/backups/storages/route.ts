import { backupJsonProxy } from "@/lib/admin-backups-proxy";

export const dynamic = "force-dynamic";

const FIELDS = [
  "name",
  "endpoint",
  "bucket",
  "prefix",
  "region",
  "enabled",
  "retention_days",
  "access_key",
  "secret_key",
];

export const GET = (request: Request) => backupJsonProxy(request, "GET", "/storages");

export const POST = (request: Request) => backupJsonProxy(request, "POST", "/storages", FIELDS);
