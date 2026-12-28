"use client";

import { useActionState } from "react";
import { registerAction } from "@/lib/auth/actions";
import { MIN_PASSWORD } from "@/lib/auth/validate";
import { PasswordField, SubmitButton, TextField } from "./fields";

export function SignupForm({ next, email }: { next: string; email?: string }) {
  const [state, action] = useActionState(registerAction, undefined);
  return (
    <form action={action} noValidate className="space-y-4">
      <input type="hidden" name="next" value={next} />
      {state?.errors?.form && (
        <p role="alert" className="rounded-xl border border-down p-3 text-sm text-down">
          {state.errors.form}
        </p>
      )}
      <TextField name="name" label="Full name" autoComplete="name" defaultValue={state?.values?.name} error={state?.errors?.name} />
      <TextField name="email" label="Email" type="email" autoComplete="email" defaultValue={state?.values?.email ?? email} error={state?.errors?.email} />
      <PasswordField name="password" label="Password" autoComplete="new-password" hint={`At least ${MIN_PASSWORD} characters.`} error={state?.errors?.password} />
      <SubmitButton>Create account</SubmitButton>
    </form>
  );
}
