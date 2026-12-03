import { useCallback, useEffect, useState } from "react";

export interface AsyncResource<T> {
  data: T | null;
  error: Error | null;
  loading: boolean;
  reload: () => void;
}

export function useAsyncResource<T>(load: (signal: AbortSignal) => Promise<T>, dependencies: readonly unknown[] = []): AsyncResource<T> {
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState<Omit<AsyncResource<T>, "reload">>({ data: null, error: null, loading: true });
  const reload = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    setState((current) => ({ ...current, error: null, loading: true }));
    void load(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setState({ data, error: null, loading: false });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          setState({ data: null, error: error instanceof Error ? error : new Error("Unexpected request failure."), loading: false });
        }
      },
    );
    return () => controller.abort();
    // Consumers pass stable client methods plus explicit scalar query dependencies.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [revision, ...dependencies]);
  return { ...state, reload };
}
