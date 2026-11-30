import { currentUser } from "@/lib/auth";
import { getHistory } from "@/lib/queries";

const MAX_IDS = 400;

/** Price history per fare id, for the cards on screen. */
export async function GET(request: Request) {
  if (!(await currentUser())) return Response.json({ error: "not logged in" }, { status: 401 });
  const ids = (new URL(request.url).searchParams.get("ids") ?? "").split(",").filter((x) => /^\d{1,9}$/.test(x)).map(Number);
  if (!ids.length || ids.length > MAX_IDS) return Response.json({ error: `1 to ${MAX_IDS} ids` }, { status: 400 });
  return Response.json(await getHistory([...new Set(ids)]), { headers: { "Cache-Control": "private, no-store" } });
}
