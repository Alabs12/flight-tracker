import { mapShapes } from "@/lib/map";

export const dynamic = "force-static";

/** Country outlines for the map without tiles. */
export function GET() {
  return Response.json(mapShapes());
}
