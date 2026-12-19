import { locationsProxy } from "@/lib/admin-locations-proxy";
type Context = { params: Promise<{ id: string }> };
export async function PATCH(request: Request, context: Context) { return locationsProxy(request, "PATCH", (await context.params).id); }
export async function DELETE(request: Request, context: Context) { return locationsProxy(request, "DELETE", (await context.params).id); }
