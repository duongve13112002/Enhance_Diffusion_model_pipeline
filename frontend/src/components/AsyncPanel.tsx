import type { ReactNode } from "react";

export function AsyncPanel({ loading, error, retry, children }: { loading: boolean; error: Error | null; retry: () => void; children: ReactNode }) {
  if (loading) return <p className="notice" role="status">Loading…</p>;
  if (error) {
    return (
      <section className="notice notice-error" role="alert">
        <h2>Unable to load this view</h2>
        <p>{error.message}</p>
        <button type="button" onClick={retry}>Try again</button>
      </section>
    );
  }
  return <>{children}</>;
}
