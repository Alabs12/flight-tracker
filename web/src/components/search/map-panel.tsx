"use client";

import dynamic from "next/dynamic";
import { Component, useState, type ReactNode } from "react";
import type { MapData } from "@/lib/map-data";
import { SimpleMap } from "./simple-map";

// MapLibre is only downloaded when a map is shown.
const TripMap = dynamic(() => import("./trip-map"), { ssr: false, loading: () => <span className="skeleton absolute inset-0 !rounded-none" role="status" aria-label="Loading map" /> });

class Guard extends Component<{ onError: () => void; children: ReactNode }, { broken: boolean }> {
  state = { broken: false };
  static getDerivedStateFromError() {
    return { broken: true };
  }
  componentDidCatch() {
    this.props.onError();
  }
  render() {
    return this.state.broken ? null : this.props.children;
  }
}

export function MapPanel({ data, onSelect }: { data: MapData; onSelect: (code: string | null) => void }) {
  const [failed, setFailed] = useState(false);
  const select = (code: string) => onSelect(code === data.selected ? null : code);
  return (
    <section aria-label="Map of destinations">
      <div className="map-box">
        {failed ? (
          <SimpleMap data={data} onSelect={select} />
        ) : (
          <Guard onError={() => setFailed(true)}>
            <TripMap data={data} onSelect={select} onFail={() => setFailed(true)} />
          </Guard>
        )}
      </div>
      {failed && (
        <p className="flex items-center justify-between gap-3 text-[0.8125rem] text-muted">
          The map tiles could not be loaded. This is the simple map.
          <button type="button" className="link" onClick={() => setFailed(false)}>Try again</button>
        </p>
      )}
    </section>
  );
}
