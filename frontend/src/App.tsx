import type { ReactElement } from "react";
import { BrowserRouter, Link, Route, Routes } from "react-router-dom";
import type { KnowledgeClient } from "./api/types";
import { KnowledgeClientProvider } from "./api/context";
import { AppShell } from "./components/AppShell";
import { RuntimeConfigProvider } from "./config/context";
import type { RuntimeConfig } from "./config/runtime";
import { DashboardPage } from "./pages/DashboardPage";
import { RecordEditorPage } from "./pages/RecordEditorPage";
import { RecordsPage } from "./pages/RecordsPage";
import { AssetsPage, ConflictsPage, GraphPage, IndexPage, ReviewsPage, RightsPage } from "./pages/OperationsPages";
import { AuditPage, BundlesPage, RetrievalPage } from "./pages/RetrievalPages";

function Unavailable({ name }: { name: string }) {
  return <section className="notice" role="status"><h1>{name} is disabled</h1><p>This feature is not enabled in the current runtime profile.</p><Link to="/">Return to dashboard</Link></section>;
}

function NotFound() {
  return <section className="notice"><h1>Page not found</h1><p>The requested curator route does not exist.</p><Link to="/">Return to dashboard</Link></section>;
}

export function App({ config, client }: { config: RuntimeConfig; client: KnowledgeClient }) {
  const feature = (enabled: boolean, name: string, page: ReactElement) => enabled ? page : <Unavailable name={name} />;
  return <RuntimeConfigProvider config={config}><KnowledgeClientProvider client={client}><BrowserRouter><AppShell config={config}><Routes>
    <Route path="/" element={<DashboardPage />} />
    <Route path="/records" element={<RecordsPage />} />
    <Route path="/records/:recordId" element={<RecordEditorPage />} />
    <Route path="/graph" element={<GraphPage />} />
    <Route path="/assets" element={feature(config.features.assetRegions, "Assets and regions", <AssetsPage />)} />
    <Route path="/rights" element={<RightsPage />} />
    <Route path="/reviews" element={<ReviewsPage />} />
    <Route path="/conflicts" element={feature(config.features.conflicts, "Conflicts", <ConflictsPage />)} />
    <Route path="/index" element={feature(config.features.index, "Index", <IndexPage />)} />
    <Route path="/retrieval" element={feature(config.features.retrieval, "Retrieval", <RetrievalPage />)} />
    <Route path="/bundles" element={feature(config.features.bundles, "Bundles", <BundlesPage />)} />
    <Route path="/audit" element={feature(config.features.auditHistory, "Audit history", <AuditPage />)} />
    <Route path="*" element={<NotFound />} />
  </Routes></AppShell></BrowserRouter></KnowledgeClientProvider></RuntimeConfigProvider>;
}
