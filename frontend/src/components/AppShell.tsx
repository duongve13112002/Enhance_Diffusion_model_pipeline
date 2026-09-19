import { useEffect, useRef, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import type { RuntimeConfig } from "../config/runtime";

const primaryLinks = [
  ["/", "Dashboard"], ["/records", "Records"], ["/graph", "Graph"],
  ["/assets", "Assets & regions"], ["/rights", "Rights"], ["/reviews", "Reviews"],
  ["/conflicts", "Conflicts"], ["/index", "Index"], ["/retrieval", "Retrieval"],
  ["/bundles", "Bundles"], ["/audit", "Audit"],
] as const;

export function AppShell({ config, children }: { config: RuntimeConfig; children: ReactNode }) {
  const location = useLocation();
  const main = useRef<HTMLElement>(null);
  const mounted = useRef(false);
  useEffect(() => {
    if (mounted.current) main.current?.focus();
    else mounted.current = true;
  }, [location.pathname]);
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <header className="masthead">
        <div><span className="eyebrow">Knowledge operations</span><strong>Curator Console</strong></div>
        <span className={config.gatewayRequired ? "gateway required" : "gateway"}>
          {config.gatewayRequired ? "Gateway required" : "Gateway optional"}
        </span>
      </header>
      <nav aria-label="Primary" className="primary-nav">
        {primaryLinks.map(([to, label]) => {
          const gated = (to === "/assets" && !config.features.assetRegions)
            || (to === "/conflicts" && !config.features.conflicts)
            || (to === "/index" && !config.features.index)
            || (to === "/retrieval" && !config.features.retrieval)
            || (to === "/bundles" && !config.features.bundles)
            || (to === "/audit" && !config.features.auditHistory);
          return gated ? null : <NavLink key={to} to={to} end={to === "/"}>{label}</NavLink>;
        })}
      </nav>
      <main id="main-content" ref={main} tabIndex={-1}>{children}</main>
      <footer>Authenticated same-origin workspace · no credentials stored in this application</footer>
    </div>
  );
}

export function PageHeader({ eyebrow, title, children }: { eyebrow: string; title: string; children: ReactNode }) {
  return <header className="page-header"><div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1></div><p>{children}</p></header>;
}

export function StatusPill({ value }: { value: string }) {
  return <span className={`status status-${value.replaceAll("_", "-")}`}>{value.replaceAll("_", " ")}</span>;
}
