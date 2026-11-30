import { redirect } from "next/navigation";
import { LoginForm } from "@/components/login-form";
import { currentUser } from "@/lib/auth";

export const metadata = { title: "Log in" };

export default async function LoginPage() {
  if (await currentUser()) redirect("/");
  return (
    <div className="mx-auto mt-[18vh] max-w-sm">
      <h1 className="mb-6 text-2xl font-semibold tracking-tight">Flight tracker</h1>
      <LoginForm />
    </div>
  );
}
