import Link from "next/link";
import { Bell } from "@/components/icons";
import { Empty } from "@/components/page-parts";
import { SearchView } from "@/components/search/search-view";
import { parseFilters, type Search } from "@/lib/filters";
import { loadSearch } from "@/lib/load-search";

export const metadata = { title: "Explore" };

export default async function ExplorePage({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const mode = parseFilters(search).trip === "world" ? "world" : "explore";
  const data = await loadSearch(mode, search);
  if (!data)
    return (
      <div className="pt-9">
        <Empty title={mode === "world" ? "No active World watch" : "No active Explore watch"} icon={<Bell />} action={<Link className="btn btn-primary" href={`/watches/new?mode=${mode}`}>Create a watch</Link>}>
          A watch tells the tracker which airports, dates and prices to follow.
        </Empty>
      </div>
    );
  // A new answer from the server (tab, watch) starts with its own address; filtering does not ask the server.
  return <SearchView key={data.now} data={data} search={search} />;
}
