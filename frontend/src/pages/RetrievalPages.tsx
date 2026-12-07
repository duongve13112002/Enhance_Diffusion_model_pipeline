import { useRef, useState, type FormEvent } from "react";
import { KnowledgeApiError } from "../api/client";
import { useKnowledgeClient } from "../api/context";
import type { Domain, ReferenceBundle, RetrievalResult } from "../api/types";
import { AsyncPanel } from "../components/AsyncPanel";
import { PageHeader, StatusPill } from "../components/AppShell";
import { PageNavigation, usePageNavigation } from "../components/PageNavigation";
import { useRuntimeConfig } from "../config/context";
import { useAsyncResource } from "../hooks/useAsyncResource";

export function RetrievalPage() {
  const client = useKnowledgeClient();
  const config = useRuntimeConfig();
  const [requirementId, setRequirementId] = useState(""); const [query, setQuery] = useState(""); const [language, setLanguage] = useState("en"); const [domain, setDomain] = useState<Domain>("other"); const [limit, setLimit] = useState(config.retrievalDefaultLimit);
  const [result, setResult] = useState<RetrievalResult | null>(null); const [selected, setSelected] = useState<Set<string>>(new Set()); const [bundle, setBundle] = useState<ReferenceBundle | null>(null); const [error, setError] = useState(""); const [loading, setLoading] = useState(false);
  const freezeAttempt = useRef<{ selection: string; key: string } | null>(null);

  async function retrieve(event: FormEvent) {
    event.preventDefault();
    freezeAttempt.current = null;
    setError(""); setBundle(null); setResult(null); setSelected(new Set()); setLoading(true);
    try {
      const next = await client.retrieve({ requirementId, query, language, domain, limit });
      setResult(next);
      setSelected(new Set(next.candidates.filter((candidate) => candidate.decision === "accepted").map((candidate) => candidate.recordId)));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Retrieval failed.");
    } finally {
      setLoading(false);
    }
  }

  async function freeze() {
    if (!result) return;
    const ids = [...selected].sort();
    const selection = JSON.stringify(ids);
    const previous = freezeAttempt.current;
    const key = previous?.selection === selection ? previous.key : crypto.randomUUID();
    freezeAttempt.current = { selection, key };
    setError(""); setBundle(null); setLoading(true);
    try {
      setBundle(await client.freezeBundle(result, ids, key));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Bundle creation failed.");
      if (reason instanceof KnowledgeApiError && (
        reason.code === "retrieval_receipt_unavailable" || reason.code === "retrieval_result_changed"
      )) {
        setResult(null);
        setSelected(new Set());
      }
    } finally {
      setLoading(false);
    }
  }
  return <><PageHeader eyebrow="Decision support" title="Retrieval playground">Inspect ranked candidates and freeze only deliberate selections.</PageHeader>
    <form className="panel form-grid" onSubmit={(event) => void retrieve(event)}><label>Requirement ID<input required value={requirementId} onChange={(event) => setRequirementId(event.target.value)} /></label><label>Language<input required value={language} onChange={(event) => setLanguage(event.target.value)} /></label><label className="full">Query<textarea required rows={3} value={query} onChange={(event) => setQuery(event.target.value)} /></label><label>Domain<select value={domain} onChange={(event) => setDomain(event.target.value as Domain)}><option value="other">other</option><option value="vietnamese_uniform">Vietnamese uniform</option><option value="hanoi_landmark">Hanoi landmark</option></select></label><label>Candidate limit<input type="number" min="1" max={config.retrievalMaxLimit} value={limit} onChange={(event) => setLimit(Number(event.target.value))} /></label><button className="primary full" disabled={loading}>{loading ? "Working…" : "Run retrieval"}</button></form>
    {error && <p role="alert" className="field-error">{error}</p>}
    {result && <section className="panel">
      <h2>Candidates</h2>
      <p>Snapshot <code>{result.snapshotId}</code></p>
      <div className="table-wrap"><table>
        <caption>Ranked retrieval decisions</caption>
        <thead><tr><th>Select</th><th>Record</th><th>Decision</th><th>Fused score</th><th>Reasons</th></tr></thead>
        <tbody>{result.candidates.map((candidate) => <tr key={candidate.recordId}>
          <td><input aria-label={`Select ${candidate.title}`} type="checkbox"
            checked={selected.has(candidate.recordId)} disabled={loading || candidate.decision !== "accepted"}
            onChange={(event) => {
              const checked = event.target.checked;
              setSelected((current) => {
                const next = new Set(current);
                if (checked) next.add(candidate.recordId);
                else next.delete(candidate.recordId);
                return next;
              });
            }} /></td>
          <th scope="row">{candidate.title}</th>
          <td><StatusPill value={candidate.decision} /></td>
          <td>{candidate.fusedScore.toFixed(3)}</td>
          <td>{candidate.reasonCodes.join(", ")}</td>
        </tr>)}</tbody>
      </table></div>
      <button className="primary" disabled={loading || selected.size === 0} onClick={() => void freeze()}>Freeze selected bundle</button>
    </section>}
    {bundle && <p className="success" role="status">Bundle {bundle.bundleId} frozen with digest {bundle.bundleSha256}.</p>}</>;
}

export function BundlesPage() {
  const client = useKnowledgeClient(); const [bundleId, setBundleId] = useState(""); const [requestedId, setRequestedId] = useState("");
  const resource = useAsyncResource((signal) => requestedId ? client.getBundle(requestedId, signal) : Promise.resolve(null), [client, requestedId]);
  return <><PageHeader eyebrow="Reproducibility" title="Bundle inspector">Inspect immutable reference_bundle_v1 evidence and destination projections.</PageHeader><form className="panel inline-form" onSubmit={(event) => { event.preventDefault(); setRequestedId(bundleId.trim()); }}><label>Bundle ID<input required value={bundleId} onChange={(event) => setBundleId(event.target.value)} /></label><button className="primary">Inspect bundle</button></form>{requestedId && <AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <section className="panel"><h2>{resource.data.bundleId}</h2><dl className="details"><div><dt>Status</dt><dd><StatusPill value={resource.data.status} /></dd></div><div><dt>SHA-256</dt><dd><code>{resource.data.bundleSha256}</code></dd></div><div><dt>Snapshot</dt><dd>{resource.data.snapshotId}</dd></div><div><dt>Ledger</dt><dd>{resource.data.ledgerId}</dd></div><div><dt>Expires</dt><dd>{resource.data.expiresAt}</dd></div><div><dt>Selected entries</dt><dd>{resource.data.selectedEntries.length}</dd></div><div><dt>Unresolved</dt><dd>{resource.data.unresolvedRequirementIds.join(", ") || "None"}</dd></div></dl><div className="split"><article><h3>Editor projection</h3><pre>{JSON.stringify(resource.data.editorProjection, null, 2)}</pre></article><article><h3>Verifier projection</h3><pre>{JSON.stringify(resource.data.verifierProjection, null, 2)}</pre></article><article><h3>Cloud verifier projection</h3><pre>{JSON.stringify(resource.data.cloudVerifierProjection, null, 2)}</pre></article></div></section>}</AsyncPanel>}</>;
}

export function AuditPage() {
  const client = useKnowledgeClient(); const page = usePageNavigation();
  const resource = useAsyncResource((signal) => client.listAuditEvents(page.cursor, signal), [client, page.cursor]);
  return <><PageHeader eyebrow="Accountability" title="Audit history">Review append-only knowledge-v1 mutations without exposing request payloads.</PageHeader><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <section className="panel table-wrap"><table><caption>{resource.data.total} audit events</caption><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Record</th><th>Version</th><th>ETag</th></tr></thead><tbody>{resource.data.items.map((event) => <tr key={event.eventId}><td>{new Date(event.occurredAt).toLocaleString()}</td><td>{event.actor}</td><td><StatusPill value={event.action} /></td><td>{event.recordId ?? "—"}</td><td>{event.versionId ?? "—"}</td><td><code>{event.recordEtag ?? "—"}</code></td></tr>)}</tbody></table></section>}</AsyncPanel><PageNavigation page={page} nextCursor={resource.data?.nextCursor} loading={resource.loading} /></>;
}
