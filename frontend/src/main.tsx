import { StrictMode, useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { HttpKnowledgeClient } from "./api/client";
import { loadRuntimeConfig, type RuntimeConfig } from "./config/runtime";
import "./styles.css";

function Bootstrap() {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<{ config: RuntimeConfig | null; error: string; loading: boolean }>({ config: null, error: "", loading: true });
  useEffect(() => {
    let active = true;
    setState({ config: null, error: "", loading: true });
    void loadRuntimeConfig().then(
      (config) => { if (active) setState({ config, error: "", loading: false }); },
      (error: unknown) => { if (active) setState({ config: null, error: error instanceof Error ? error.message : "Runtime configuration failed.", loading: false }); },
    );
    return () => { active = false; };
  }, [attempt]);
  const client = useMemo(() => state.config ? new HttpKnowledgeClient(state.config) : null, [state.config]);
  if (state.loading) return <main className="bootstrap"><p role="status">Loading curator configuration…</p></main>;
  if (!state.config) return <main className="bootstrap"><section className="notice notice-error" role="alert"><h1>Curator cannot start</h1><p>{state.error}</p><button onClick={() => { setAttempt(attempt + 1); setState({ config: null, error: "", loading: true }); }}>Retry configuration</button></section></main>;
  return <App config={state.config} client={client!} />;
}

const root = document.getElementById("root");
if (!root) throw new Error("Application root element is missing.");
createRoot(root).render(<StrictMode><Bootstrap /></StrictMode>);
