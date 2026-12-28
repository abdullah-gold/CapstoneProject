"use server";

import { redirect } from "next/navigation";
import { getAuthProvider } from "./index";
import { safeNext } from "./redirect";
import { createSession, destroySession } from "./session";
import { validateLogin, validateRegister, type FieldErrors } from "./validate";

export type FormState =
  | { errors?: FieldErrors; values?: { name?: string; email?: string } }
  | undefined;

const text = (fd: FormData, key: string) => String(fd.get(key) ?? "");

export async function loginAction(_prev: FormState, formData: FormData): Promise<FormState> {
  const email = text(formData, "email").trim();
  const password = text(formData, "password");
  const next = safeNext(formData.get("next"));

  const errors = validateLogin(email, password);
  if (Object.keys(errors).length > 0) return { errors, values: { email } };

  const res = await getAuthProvider().login(email, password);
  if (res.status === "error") return { errors: { form: res.message }, values: { email } };

  await createSession(res.data.token);
  redirect(next);
}

export async function registerAction(_prev: FormState, formData: FormData): Promise<FormState> {
  const name = text(formData, "name").trim();
  const email = text(formData, "email").trim();
  const password = text(formData, "password");
  const next = safeNext(formData.get("next"));

  const errors = validateRegister(name, email, password);
  if (Object.keys(errors).length > 0) return { errors, values: { name, email } };

  const res = await getAuthProvider().register(name, email, password);
  if (res.status === "error") return { errors: { form: res.message }, values: { name, email } };

  await createSession(res.data.token);
  redirect(next);
}

export async function logoutAction() {
  await destroySession();
  redirect("/");
}
