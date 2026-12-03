/** MapLibre with OpenFreeMap's dark style, reduced to the app's colours. Browser only. */
import * as maplibregl from "maplibre-gl";
import type { StyleSpecification } from "maplibre-gl";
import { restyle } from "./trip-map";

// MapLibre's worker is a file of its own; the bundler puts it next to the app's other files.
maplibregl.setWorkerUrl(new URL("maplibre-gl/dist/maplibre-gl-worker.mjs", import.meta.url).toString());

const STYLE = "https://tiles.openfreemap.org/styles/dark";
/** Without a single tile by then, the map counts as failed. */
export const GIVE_UP_MS = 12_000;

export const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

export async function loadStyle(signal: AbortSignal): Promise<StyleSpecification> {
  const response = await fetch(STYLE, { signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]) });
  if (!response.ok) throw new Error(`style ${response.status}`);
  return restyle(await response.json()) as StyleSpecification;
}

export { maplibregl };
