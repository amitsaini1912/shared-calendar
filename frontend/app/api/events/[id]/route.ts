import { NextRequest } from "next/server";
import { proxy } from "@/lib/backend";

export const dynamic = "force-dynamic";

type Ctx = { params: { id: string } };

export async function PATCH(req: NextRequest, { params }: Ctx) {
  return proxy(`/events/${encodeURIComponent(params.id)}`, { method: "PATCH", body: await req.text() });
}

export async function DELETE(_req: NextRequest, { params }: Ctx) {
  return proxy(`/events/${encodeURIComponent(params.id)}`, { method: "DELETE" });
}
