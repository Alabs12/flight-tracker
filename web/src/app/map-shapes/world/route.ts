import { worldShapes } from "@/lib/map";

export const dynamic = "force-static";

/** Country outlines of the whole world for the map without tiles. */
export function GET() {
  return Response.json(worldShapes());
}
