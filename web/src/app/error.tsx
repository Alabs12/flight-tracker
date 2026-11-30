"use client";

import { Warning } from "@/components/icons";
import { Empty } from "@/components/page-parts";

export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <div className="pt-9">
      <Empty title="Something went wrong" icon={<Warning />} action={<button className="btn btn-primary" onClick={reset}>Try again</button>}>
        The page could not be loaded. If this keeps happening, the database may be unreachable.
      </Empty>
    </div>
  );
}
