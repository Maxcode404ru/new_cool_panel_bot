import { backupQueryProxy } from "@/lib/admin-backups-proxy";

export const dynamic = "force-dynamic";

export const GET = (request: Request) =>
  backupQueryProxy(request, "GET", "/files", ["storage_id", "cursor"]);
