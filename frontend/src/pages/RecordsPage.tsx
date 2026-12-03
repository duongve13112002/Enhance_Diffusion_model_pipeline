import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useKnowledgeClient } from "../api/context";
import type { ImportValidation, LifecycleState } from "../api/types";
import { AsyncPanel } from "../components/AsyncPanel";
import { PageHeader, StatusPill } from "../components/AppShell";
import { PageNavigation, usePageNavigation } from "../components/PageNavigation";
import { useRuntimeConfig } from "../config/context";
import { useAsyncResource } from "../hooks/useAsyncResource";

export function RecordsPage() {
  const client = useKnowledgeClient();
  const config = useRuntimeConfig();
  const page = usePageNavigation();
  const [search, setSearch] = useState("");
  const [state, setState] = useState<LifecycleState | "all">("all");
  const [submittedSearch, setSubmittedSearch] = useState("");
  const [importText, setImportText] = useState("");
  const [validation, setValidation] = useState<ImportValidation | null>(null);
  const [importStatus, setImportStatus] = useState("");
  const [actionError, setActionError] = useState("");
  const records = useAsyncResource(
    (signal) => client.listRecords({ search: submittedSearch, state, limit: config.pageSize,
      ...(page.cursor === undefined ? {} : { cursor: page.cursor }) }, signal),
    [client, submittedSearch, state, config.pageSize, page.cursor],
  );
  function filter(event: FormEvent) { event.preventDefault(); page.reset(); setSubmittedSearch(search.trim()); }
  async function validate() {
    setActionError(""); setImportStatus(""); setValidation(null);
    try { setValidation(await client.validateImport(importText)); } catch (error) { setActionError(error instanceof Error ? error.message : "Validation failed."); }
  }
  async function importValidated() {
    setActionError("");
    try {
      const receipt = await client.importRecords(importText, crypto.randomUUID());
      setImportStatus(`Imported ${receipt.createdRecords} records as drafts.`); setImportText(""); setValidation(null); page.reset(); records.reload();
    } catch (error) { setActionError(error instanceof Error ? error.message : "Import failed."); }
  }
  return <><PageHeader eyebrow="Corpus" title="Knowledge records">Search, inspect, and import draft records.</PageHeader>
    <section className="panel"><h2>Find records</h2><form className="inline-form" onSubmit={filter}>
      <label>Search<input value={search} onChange={(event) => setSearch(event.target.value)} /></label>
      <label>Lifecycle state<select value={state} onChange={(event) => { page.reset(); setState(event.target.value as LifecycleState | "all"); }}>
        {(["all", "draft", "active", "rejected", "superseded", "withdrawn"] as const).map((value) => <option key={value} value={value}>{value.replaceAll("_", " ")}</option>)}
      </select></label><button type="submit">Apply filters</button></form></section>
    <AsyncPanel loading={records.loading} error={records.error} retry={records.reload}>
      <section className="panel"><h2>Results</h2>{records.data?.items.length ? <div className="table-wrap"><table><caption>{records.data.total} matching records</caption><thead><tr><th>Title</th><th>Kind</th><th>Lifecycle</th><th>Review</th><th>Updated</th></tr></thead><tbody>{records.data.items.map((record) => <tr key={record.recordId}><th><Link to={`/records/${encodeURIComponent(record.recordId)}`}>{record.title}</Link></th><td>{record.kind.replaceAll("_", " ")}</td><td><StatusPill value={record.lifecycleState} /></td><td><StatusPill value={record.reviewState} /></td><td>{new Date(record.updatedAt).toLocaleString()}</td></tr>)}</tbody></table></div> : <p className="empty">No records match this view.</p>}</section>
    </AsyncPanel>
    <PageNavigation page={page} nextCursor={records.data?.nextCursor} loading={records.loading} />
    <section className="panel"><h2>Import JSON Lines</h2><p>Imports are validated first and always create drafts.</p>
      <label>Records<textarea rows={7} value={importText} onChange={(event) => { setImportText(event.target.value); setValidation(null); }} /></label>
      <div className="button-row"><button type="button" disabled={!importText.trim()} onClick={() => void validate()}>Validate import</button><button type="button" className="primary" disabled={!validation?.valid} onClick={() => void importValidated()}>Import validated drafts</button></div>
      {validation && <p role="status">{validation.valid ? `${validation.recordCount} records and ${validation.assetCount} assets are valid.` : `${validation.errors.length} validation errors.`}</p>}
      {validation?.errors.map((error) => <p className="field-error" key={`${String(error.line)}-${error.code}`}>{error.code}: {error.message}</p>)}
      {actionError && <p role="alert" className="field-error">{actionError}</p>}{importStatus && <p role="status" className="success">{importStatus}</p>}
    </section></>;
}
