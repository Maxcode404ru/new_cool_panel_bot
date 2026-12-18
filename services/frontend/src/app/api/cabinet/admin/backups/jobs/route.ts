import { backupJsonProxy } from "@/lib/admin-backups-proxy";

export const dynamic = "force-dynamic";

export const GET = (request: Request) => backupJsonProxy(request, "GET", "/jobs");

export const POST = (request: Request) => backupJsonProxy(request, "POST", "/jobs");
