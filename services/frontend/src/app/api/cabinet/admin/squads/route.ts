import { adminOrderProxy } from "@/lib/admin-order-proxy";
export const dynamic = "force-dynamic";
export const GET = (request: Request) => adminOrderProxy(request, "squads", "GET");
