const Bar = ({ className }: { className: string }) => <span className={`skeleton block ${className}`} />;

export function CardSkeleton() {
  return (
    <div className="card grid gap-6 p-5 min-[720px]:grid-cols-[1fr_11rem]">
      <div className="space-y-7">
        {[0, 1].map((i) => (
          <div key={i} className="flex items-center gap-4">
            <Bar className="size-9 !rounded-full" />
            <Bar className="h-10 w-16" />
            <Bar className="h-2 flex-1" />
            <Bar className="h-10 w-16" />
          </div>
        ))}
      </div>
      <div className="flex flex-col items-end gap-3"><Bar className="h-8 w-24" /><Bar className="h-4 w-32" /><Bar className="h-11 w-full !rounded-xl" /></div>
    </div>
  );
}

/** Same outline as the search page, so nothing jumps. */
export function SearchSkeleton() {
  return (
    <div role="status" aria-label="Loading flights" className="space-y-4 pt-4">
      <Bar className="h-[4.75rem] w-full !rounded-2xl" />
      <Bar className="h-[4.75rem] w-full !rounded-2xl" />
      <div className="grid gap-6 min-[1024px]:grid-cols-[16.5rem_1fr]">
        <div className="card hidden space-y-5 p-5 min-[1024px]:block">{Array.from({ length: 9 }, (_, i) => <Bar key={i} className="h-5 w-full" />)}</div>
        <div className="space-y-4">
          <Bar className="h-[4.5rem] w-full !rounded-2xl" />
          {[0, 1, 2, 3].map((i) => <CardSkeleton key={i} />)}
        </div>
      </div>
    </div>
  );
}

export function PageSkeleton() {
  return (
    <div role="status" aria-label="Loading" className="pt-9">
      <Bar className="h-8 w-48" />
      <div className="mt-6 grid gap-4 min-[720px]:grid-cols-3">{[0, 1, 2, 3, 4, 5].map((i) => <div key={i} className="card space-y-3 p-5"><Bar className="h-4 w-24" /><Bar className="h-7 w-32" /><Bar className="h-4 w-full" /></div>)}</div>
    </div>
  );
}
