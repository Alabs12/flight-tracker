import { redirect } from "next/navigation";
import { Plane } from "@/components/icons";
import { LoginForm } from "@/components/login-form";
import { currentUser } from "@/lib/auth";

export const metadata = { title: "Log in" };

export default async function LoginPage() {
  if (await currentUser()) redirect("/");
  return (
    <div className="mx-auto mt-[18vh] max-w-sm">
      <div className="card p-6">
        <span className="mb-4 flex size-11 items-center justify-center rounded-xl bg-accent text-accent-ink"><Plane size={24} /></span>
        <h1 className="mb-5 text-2xl font-semibold tracking-tight">Flight tracker</h1>
        <LoginForm />
      </div>
    </div>
  );
}
