import { countryFeatures } from "@/lib/country-shapes";

export const dynamic = "force-static";

/** Country outlines for the Visited map: a click on a country can mark all its cities. */
export function GET() {
  return Response.json(countryFeatures());
}
