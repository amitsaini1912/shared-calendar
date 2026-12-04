import { NextRequest } from "next/server";
import { proxy } from "@/lib/backend";

export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  return proxy(`/events?${req.nextUrl.searchParams.toString()}`, { method: "GET" });
}

export async function POST(req: NextRequest) {
  return proxy("/events", { method: "POST", body: await req.text() });
}
