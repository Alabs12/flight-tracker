import { Section } from "@/components/hero";
import { OriginForms, SettingsForm, UserForm } from "@/components/settings-forms";
import { requireOwner } from "@/lib/auth";
import { getAppSettings, getOrigins, getUsers } from "@/lib/queries";

export const metadata = { title: "Settings" };

export default async function SettingsPage() {
  await requireOwner();
  const [origins, values, users] = await Promise.all([getOrigins(), getAppSettings(), getUsers()]);
  return (
    <>
      <h1 className="pt-5 text-2xl font-semibold tracking-tight min-[860px]:pt-9">Settings</h1>
      <Section title="Departure times">
        <p className="mb-3 text-[0.8125rem] text-muted">Earliest flight you can catch after a full working day (free) and after a half day (costs 0.5 vacation day).</p>
        <OriginForms origins={origins} />
      </Section>
      <Section title="People">
        <p className="mb-3 text-[0.8125rem] text-muted">Friends log in with their own password, have their own watches and get alerts in their own chat. Leave your own chat id empty to use the TELEGRAM_CHAT_ID secret.</p>
        <div className="space-y-6">
          {users.map((u) => <UserForm key={u.id} user={u} />)}
          <details>
            <summary className="link">Add a friend</summary>
            <UserForm user={null} />
          </details>
        </div>
      </Section>
      <Section title="Engine"><SettingsForm values={values} /></Section>
    </>
  );
}
