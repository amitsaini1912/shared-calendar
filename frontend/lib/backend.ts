import { getServerSession } from "next-auth";
import { authOptions } from "./auth";

/**
 * Server-side proxy to the FastAPI backend. The service key never reaches the
 * browser; the user's identity comes from the verified NextAuth Google session.
 */
export async function proxy(path: string, init: { method: string; body?: string }) {
  const session = await getServerSession(authOptions);
  if (!session?.user?.email) {
    return Response.json({ detail: "Not signed in" }, { status: 401 });
  }
  const res = await fetch(`${process.env.BACKEND_URL}${path}`, {
    method: init.method,
    body: init.body,
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${process.env.FRONTEND_SERVICE_KEY}`,
      "X-User-Email": session.user.email,
      "X-User-Name": session.user.name || session.user.email,
    },
  });
  const text = await res.text();
  return new Response(text, {
    status: res.status,
    headers: { "Content-Type": res.headers.get("Content-Type") || "application/json" },
  });
}
