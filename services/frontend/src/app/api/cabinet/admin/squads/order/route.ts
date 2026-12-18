import { adminOrderProxy } from "@/lib/admin-order-proxy";
export const PUT = (request: Request) => adminOrderProxy(request, "squads", "PUT");
