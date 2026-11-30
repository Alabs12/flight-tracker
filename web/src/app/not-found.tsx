import Link from "next/link";
import { SearchIcon } from "@/components/icons";
import { Empty } from "@/components/page-parts";

export default function NotFound() {
  return (
    <div className="pt-9">
      <Empty title="Page not found" icon={<SearchIcon />} action={<Link className="btn btn-primary" href="/">To the flights</Link>}>The address does not exist, or the watch was deleted.</Empty>
    </div>
  );
}
