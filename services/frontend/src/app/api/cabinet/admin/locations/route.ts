import { locationsProxy } from "@/lib/admin-locations-proxy";
export const dynamic = "force-dynamic";
export const GET = (request: Request) => locationsProxy(request, "GET");
export const POST = (request: Request) => locationsProxy(request, "POST");
