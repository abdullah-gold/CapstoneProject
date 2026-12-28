"use client";

import { useActionState } from "react";
import { loginAction } from "@/lib/auth/actions";
import { PasswordField, SubmitButton, TextField } from "./fields";

export function LoginForm({ next }: { next: string }) {
  const [state, action] = useActionState(loginAction, undefined);
  return (
    <form action={action} noValidate className="space-y-4">
      <input type="hidden" name="next" value={next} />
      {state?.errors?.form && (
        <p role="alert" className="rounded-xl border border-down p-3 text-sm text-down">
          {state.errors.form}
        </p>
      )}
      <TextField name="email" label="Email" type="email" autoComplete="email" defaultValue={state?.values?.email} error={state?.errors?.email} />
      <PasswordField name="password" label="Password" autoComplete="current-password" error={state?.errors?.password} />
      <SubmitButton>Sign in</SubmitButton>
    </form>
  );
}
