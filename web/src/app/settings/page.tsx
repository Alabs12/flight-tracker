import { OriginForms, SettingsForm, UserForm } from "@/components/settings-forms";
import { requireOwner } from "@/lib/auth";
import { getAppSettings, getOrigins, getUsers } from "@/lib/queries";

export const metadata = { title: "Settings" };

export default async function SettingsPage() {
  await requireOwner();
  const [origins, values, users] = await Promise.all([getOrigins(), getAppSettings(), getUsers()]);
  return (
    <div className="space-y-8">
      <h1 className="text-xl font-semibold">Settings</h1>
      <section>
        <h2 className="mb-2 font-semibold">Departure times per origin</h2>
        <p className="mb-3 max-w-2xl text-sm text-muted">Earliest flight you can catch after a full working day (free) and after a half day (costs 0.5 vacation day).</p>
        <OriginForms origins={origins} />
      </section>
      <section>
        <h2 className="mb-2 font-semibold">People</h2>
        <p className="mb-3 max-w-2xl text-sm text-muted">Friends log in with their own password, have their own watches and get alerts in their own chat. Leave your own chat id empty to use the TELEGRAM_CHAT_ID secret.</p>
        <div className="space-y-3">
          {users.map((u) => <UserForm key={u.id} user={u} />)}
          <details className="card p-4">
            <summary className="font-medium">Add a friend</summary>
            <div className="mt-3"><UserForm user={null} /></div>
          </details>
        </div>
      </section>
      <section>
        <h2 className="mb-3 font-semibold">Engine</h2>
        <SettingsForm values={values} />
      </section>
    </div>
  );
}
