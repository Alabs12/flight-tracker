import { dealText, euroShort } from "@/lib/format";
import type { Cluster } from "@/lib/trip-map";

/** A destination (or several close together) on the map. Green when the trip is under the limit, or a deal in World. */
export function PricePill({ cluster, selected, dim = false, onClick }: { cluster: Cluster; selected: boolean; dim?: boolean; onClick: () => void }) {
  const more = cluster.places.length - 1;
  const names = cluster.places.map((p) => p.city).join(", ");
  const first = cluster.places[0];
  const deal = dealText(cluster.pct);
  return (
    <button
      type="button"
      className="price-pill"
      data-tone={cluster.under ? "good" : undefined}
      data-dim={dim || undefined}
      data-visited={cluster.visited || undefined}
      aria-pressed={selected}
      title={names}
      aria-label={more ? `${more + 1} destinations from ${euroShort(cluster.price)}: ${names}` : `${first.city}, from ${euroShort(cluster.price)}, ${first.n} trip${first.n === 1 ? "" : "s"}${deal && `, ${deal} below usual`}${cluster.visited ? ", visited" : ""}`}
      onClick={onClick}
    >
      {selected && <span>{first.city}</span>}
      {euroShort(cluster.price)}
      {deal && <span className="font-medium opacity-80">{deal}</span>}
      {more > 0 && <span className="font-normal opacity-70">+{more}</span>}
    </button>
  );
}
