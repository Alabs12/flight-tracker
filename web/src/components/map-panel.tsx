"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Component, useState, useTransition, type ReactNode } from "react";
import type { MapData } from "@/lib/load-mode";
import { SimpleMap } from "./simple-map";

// MapLibre is only downloaded when the map is opened.
const TripMap = dynamic(() => import("./trip-map"), { ssr: false, loading: () => <p className="absolute inset-0 flex items-center justify-center text-sm text-dim">Loading map…</p> });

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

/** `placeHref` is the current address with "__" where the destination goes. */
export function MapPanel({ data, toggleHref, clearHref, placeHref }: { data: MapData | null; toggleHref: string; clearHref: string; placeHref: string }) {
  const router = useRouter();
  const [failed, setFailed] = useState(false);
  const [pending, start] = useTransition();
  const go = (href: string) => start(() => router.replace(href, { scroll: false }));
  const select = (code: string) => go(code === data?.selected ? clearHref : placeHref.replace("__", code));
  return (
    <section className="mt-9" aria-label="Map of destinations">
      <div className="mb-1 flex min-h-11 items-center justify-between gap-3">
        <h2 className="section-label">Map</h2>
        <span className="flex gap-4">
          {data?.selected && <Link className="link" scroll={false} replace href={clearHref}>Show all</Link>}
          <Link className="link" scroll={false} replace href={toggleHref}>{data ? "Hide" : "Show"}</Link>
        </span>
      </div>
      {data && (
        <>
          <div className="map-box" aria-busy={pending}>
            {failed ? (
              <SimpleMap data={data} onSelect={select} />
            ) : (
              <Guard onError={() => setFailed(true)}>
                <TripMap data={data} onSelect={select} onFail={() => setFailed(true)} />
              </Guard>
            )}
          </div>
          {failed && (
            <p className="flex items-center justify-between gap-3 text-[0.8125rem] text-dim">
              The map tiles could not be loaded. This is the simple map.
              <button type="button" className="link" onClick={() => setFailed(false)}>Try again</button>
            </p>
          )}
        </>
      )}
    </section>
  );
}
