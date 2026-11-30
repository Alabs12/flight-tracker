"use client";

import { useActionState } from "react";
import { login } from "@/lib/actions";

export function LoginForm() {
  const [state, action, pending] = useActionState(login, null);
  return (
    <form action={action} className="card space-y-4 p-5">
      <div>
        <label className="label" htmlFor="password">Password</label>
        <input id="password" name="password" type="password" autoComplete="current-password" required autoFocus className="field" />
      </div>
      {state && !state.ok && <p role="alert" className="text-sm text-bad">{state.message}</p>}
      <button className="btn btn-primary w-full" disabled={pending}>{pending ? "Logging in…" : "Log in"}</button>
    </form>
  );
}
