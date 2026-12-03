import Link from "next/link";
import { Left } from "@/components/icons";
import { PageHead } from "@/components/page-parts";
import { VisitedView } from "@/components/visited/visited-view";
import { requireUser } from "@/lib/auth";
import { countryCodes } from "@/lib/country-shapes";
import { getPlaces, getVisited } from "@/lib/queries";

export const metadata = { title: "Visited" };

export default async function VisitedPage() {
  const user = await requireUser();
  const [places, visited] = await Promise.all([getPlaces(), getVisited(user.id)]);
  return (
    <>
      <PageHead title="Visited places" detail="Never a Telegram message for these. Explore hides them unless you ask for them, and dims them then. Airports of one city count as one place.">
        {user.isOwner && <Link className="btn btn-sm !pl-2" href="/settings"><Left />Settings</Link>}
      </PageHead>
      <VisitedView places={places} initial={visited} codes={countryCodes(places)} />
    </>
  );
}
