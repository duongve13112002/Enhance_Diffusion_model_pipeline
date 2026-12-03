import { useEffect, useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";
import { KnowledgeApiError } from "../api/client";
import { useKnowledgeClient } from "../api/context";
import { prepareDraftPayload } from "../api/mapping";
import type { KnowledgePayload } from "../api/types";
import { AsyncPanel } from "../components/AsyncPanel";
import { PageHeader, StatusPill } from "../components/AppShell";
import { useAsyncResource } from "../hooks/useAsyncResource";

function parsePayload(value: string): KnowledgePayload {
  const parsed: unknown = JSON.parse(value);
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed) || !("kind" in parsed) || typeof parsed.kind !== "string") {
    throw new Error("Payload must be an object with a knowledge-v1 kind discriminator.");
  }
  return parsed as KnowledgePayload;
}

export function RecordEditorPage() {
  const client = useKnowledgeClient(); const { recordId = "" } = useParams();
  const resource = useAsyncResource((signal) => client.getRecord(recordId, signal), [client, recordId]);
  const [payload, setPayload] = useState("{}"); const [message, setMessage] = useState(""); const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (resource.data) setPayload(JSON.stringify(resource.data.payload, null, 2)); }, [resource.data]);
  const current = resource.data;
  const draft = current !== null && current.lifecycleState === "draft" && current.reviewState === "draft";
  const editable = draft && current.kind !== "asset_region" && current.kind !== "conflict";
  const submittable = draft && current.kind !== "conflict";
  const dirty = editable && payload !== JSON.stringify(current.payload, null, 2);
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!resource.data || !editable || busy || resource.loading) return;
    setError(""); setMessage(""); setBusy(true);
    try {
      const proposed = prepareDraftPayload(resource.data.payload, parsePayload(payload));
      const updated = await client.updateRecord(recordId, { payload: proposed }, resource.data.etag);
      setMessage(`Created revision ${updated.revisionNumber}.`); resource.reload();
    }
    catch (reason) { if (reason instanceof KnowledgeApiError && reason.status === 412) setError("This record changed elsewhere. Reload before saving again."); else setError(reason instanceof Error ? reason.message : "Save failed."); }
    finally { setBusy(false); }
  }
  async function submit() {
    if (!resource.data || !submittable || dirty || busy || resource.loading) return;
    setError(""); setMessage(""); setBusy(true);
    try {
      await client.submitReview(recordId, resource.data.etag, crypto.randomUUID());
      setMessage("Submitted for review.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Submission could not be confirmed.");
    } finally {
      // A lost response may follow a committed write. Re-read the head before another action.
      resource.reload();
      setBusy(false);
    }
  }
  return <><PageHeader eyebrow="Versioned payload editor" title={resource.data?.title ?? "Record"}>Edit one typed knowledge-v1 payload; saving creates a new immutable revision.</PageHeader>
    <AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <form className="panel form-grid" onSubmit={(event) => void save(event)}>
      <dl className="details full"><div><dt>Kind</dt><dd>{resource.data.kind}</dd></div><div><dt>Version</dt><dd>{resource.data.versionId} · revision {resource.data.revisionNumber}</dd></div><div><dt>Lifecycle</dt><dd><StatusPill value={resource.data.lifecycleState} /></dd></div><div><dt>Review</dt><dd><StatusPill value={resource.data.reviewState} /></dd></div><div><dt>Payload SHA-256</dt><dd><code>{resource.data.payloadSha256}</code></dd></div></dl>
      {!draft && <p role="status" className="notice full">This version is not editable while it is submitted for review or no longer a draft.</p>}
      {draft && !editable && <p role="status" className="notice full">Use the dedicated curation workflow for this payload.</p>}
      <label className="full">Typed payload (JSON)<textarea className="code" required rows={20} value={payload} disabled={!editable || busy} onChange={(event) => setPayload(event.target.value)} /></label>
      <div className="button-row full">
        <button className="primary" type="submit" disabled={!editable || busy}>Create revision</button>
        {submittable && <button type="button" disabled={dirty || busy} onClick={() => void submit()}>Submit for review</button>}
        <button type="button" disabled={busy} onClick={resource.reload}>Reload</button>
      </div>
      {dirty && <p className="notice full">Save the draft before submitting it for review.</p>}
      {error && <p role="alert" className="field-error full">{error}</p>}{message && <p role="status" className="success full">{message}</p>}
    </form>}</AsyncPanel></>;
}
