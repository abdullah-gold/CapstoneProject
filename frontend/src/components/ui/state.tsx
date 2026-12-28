export function ErrorState({ message }: { message: string }) {
  return (
    <div role="status" className="rounded-card border border-border bg-surface p-6">
      <p className="font-semibold">Data is unavailable right now</p>
      <p className="mt-1 text-sm text-muted">{message}</p>
    </div>
  );
}

export function EmptyState({ message }: { message: string }) {
  return (
    <div role="status" className="rounded-card border border-border p-6 text-sm text-muted">
      {message}
    </div>
  );
}
