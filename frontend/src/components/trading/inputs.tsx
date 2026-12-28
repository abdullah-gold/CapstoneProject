"use client";

import { useId } from "react";

export function SelectField({
  name,
  label,
  value,
  onChange,
  options,
}: {
  name: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: { value: string; label: string }[];
}) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-sm font-semibold">{label}</label>
      <select
        id={id}
        name={name}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-12 w-full rounded-xl border border-border bg-background px-3 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-primary"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
    </div>
  );
}

export function FormMessage({ ok, message, error }: { ok?: boolean; message?: string; error?: string }) {
  if (error) {
    return <p role="alert" className="rounded-xl border border-down p-3 text-sm text-down">{error}</p>;
  }
  if (ok && message) {
    return <p role="status" className="rounded-xl border border-up p-3 text-sm text-up">{message}</p>;
  }
  return null;
}
