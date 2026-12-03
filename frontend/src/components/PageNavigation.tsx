import { useState } from "react";

export function usePageNavigation() {
  const [history, setHistory] = useState<string[]>([]);
  return {
    cursor: history.at(-1),
    next: (cursor: string) => setHistory((current) => [...current, cursor]),
    previous: () => setHistory((current) => current.slice(0, -1)),
    reset: () => setHistory([]),
  };
}

export function PageNavigation({ page, nextCursor, loading }: {
  page: ReturnType<typeof usePageNavigation>;
  nextCursor?: string | null | undefined;
  loading: boolean;
}) {
  if (!nextCursor && !page.cursor) return null;
  return <nav className="button-row" aria-label="Pagination">
    {page.cursor && <button type="button" disabled={loading} onClick={page.previous}>Previous page</button>}
    {nextCursor && <button type="button" disabled={loading} onClick={() => page.next(nextCursor)}>Next page</button>}
  </nav>;
}
