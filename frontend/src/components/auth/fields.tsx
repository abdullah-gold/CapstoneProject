"use client";

import { useId, useState } from "react";
import { useFormStatus } from "react-dom";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type Common = {
  name: string;
  label: string;
  error?: string;
  hint?: string;
  autoComplete?: string;
  defaultValue?: string;
};

const inputCls =
  "h-12 w-full rounded-xl border bg-background px-4 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-primary";

function Wrap({ id, label, error, hint, children }: { id: string; label: string; error?: string; hint?: string; children: React.ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-sm font-semibold">
        {label}
      </label>
      {children}
      {error ? (
        <p id={`${id}-msg`} className="mt-1.5 text-sm text-down">{error}</p>
      ) : hint ? (
        <p id={`${id}-msg`} className="mt-1.5 text-sm text-muted">{hint}</p>
      ) : null}
    </div>
  );
}

export function TextField({
  name,
  label,
  type = "text",
  error,
  hint,
  autoComplete,
  defaultValue,
  value,
  onChange,
  inputMode,
}: Common & {
  type?: string;
  value?: string;
  onChange?: (value: string) => void;
  inputMode?: "decimal" | "numeric" | "text";
}) {
  const id = useId();
  return (
    <Wrap id={id} label={label} error={error} hint={hint}>
      <input
        id={id}
        name={name}
        type={type}
        autoComplete={autoComplete}
        inputMode={inputMode}
        {...(value !== undefined ? { value, onChange: (e) => onChange?.(e.target.value) } : { defaultValue })}
        aria-invalid={error ? true : undefined}
        aria-describedby={error || hint ? `${id}-msg` : undefined}
        className={cn(inputCls, error ? "border-down" : "border-border")}
      />
    </Wrap>
  );
}

export function PasswordField({ name, label, error, hint, autoComplete }: Common) {
  const id = useId();
  const [show, setShow] = useState(false);
  return (
    <Wrap id={id} label={label} error={error} hint={hint}>
      <div className="relative">
        <input
          id={id}
          name={name}
          type={show ? "text" : "password"}
          autoComplete={autoComplete}
          aria-invalid={error ? true : undefined}
          aria-describedby={error || hint ? `${id}-msg` : undefined}
          className={cn(inputCls, "pr-20", error ? "border-down" : "border-border")}
        />
        <button
          type="button"
          aria-label={show ? "Hide password" : "Show password"}
          aria-pressed={show}
          onClick={() => setShow((s) => !s)}
          className="absolute inset-y-0 right-2 my-auto h-9 rounded-lg px-3 text-sm font-semibold text-primary hover:bg-surface focus-visible:outline-2 focus-visible:outline-primary"
        >
          {show ? "Hide" : "Show"}
        </button>
      </div>
    </Wrap>
  );
}

export function SubmitButton({ children }: { children: React.ReactNode }) {
  const { pending } = useFormStatus();
  return (
    <Button type="submit" size="lg" disabled={pending} className="w-full">
      {pending ? "Please wait…" : children}
    </Button>
  );
}
