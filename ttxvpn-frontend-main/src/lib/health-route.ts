import { NextResponse } from "next/server";
import { BACKEND_URL } from "@/lib/api/client";
import { buildBackendUrl } from "@/lib/api/backend-url";
import { createHealthProbe } from "@/lib/health-probe";

const NO_STORE = { "Cache-Control": "no-store" };
const probe = createHealthProbe();
const BACKEND_READY_URL = buildBackendUrl(BACKEND_URL, "/health/ready");

export async function getHealthReadyResponse() {
  const result = await probe(BACKEND_READY_URL);
  return NextResponse.json(result, { status: result.ok ? 200 : 503, headers: NO_STORE });
}
