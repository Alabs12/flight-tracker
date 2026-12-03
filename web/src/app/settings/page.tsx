import Link from "next/link";
import { Globe, Leave } from "@/components/icons";
import { PageHead, Section } from "@/components/page-parts";
import { OriginForms, SettingsForm, UserForm } from "@/components/settings-forms";
import { logout } from "@/lib/actions";
import { requireOwner } from "@/lib/auth";
import { getAppSettings, getOrigins, getUsers, getVisited } from "@/lib/queries";

export const metadata = { title: "Settings" };

export default async function SettingsPage() {
  const owner = await requireOwner();
  const [origins, values, users, visited] = await Promise.all([getOrigins(), getAppSettings(), getUsers(), getVisited(owner.id)]);
  return (
    <>
      <PageHead title="Settings">
        <form action={logout}><button className="btn btn-sm"><Leave />Log out</button></form>
      </PageHead>
      <div className="grid items-start gap-x-6 gap-y-9 min-[1024px]:grid-cols-2">
        <Section className="" title="Departure times" note="Earliest flight you can catch after a full working day (free) and after a half day (costs 0.5 vacation day).">
          <OriginForms origins={origins} />
        </Section>
        <Section className="" title="People" note="Friends log in with their own password, have their own watches and get alerts in their own chat. Leave your own chat id empty to use the TELEGRAM_CHAT_ID secret.">
          <div className="space-y-5">
            {users.map((u) => <UserForm key={u.id} user={u} />)}
            <details>
              <summary className="link">Add a friend</summary>
              <UserForm user={null} />
            </details>
          </div>
        </Section>
      </div>
      <Section title="Visited places" note="Places you have been to never trigger a message, and Explore hides them unless you ask for them.">
        <Link className="btn" href="/settings/visited"><Globe />Open the map{visited.length > 0 && <span className="text-muted">({visited.length} visited)</span>}</Link>
      </Section>
      <Section title="Engine"><SettingsForm values={values} /></Section>
    </>
  );
}
