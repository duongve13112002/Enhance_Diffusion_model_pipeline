import { useState, type FormEvent } from "react";
import { useKnowledgeClient } from "../api/context";
import type { RightsDecision, RightsPolicy } from "../api/types";
import { AsyncPanel } from "../components/AsyncPanel";
import { PageHeader, StatusPill } from "../components/AppShell";
import { useAsyncResource } from "../hooks/useAsyncResource";

function ActionMessage({ error, message }: { error: string; message: string }) {
  return <>{error && <p role="alert" className="field-error">{error}</p>}{message && <p role="status" className="success">{message}</p>}</>;
}

export function GraphPage() {
  const client = useKnowledgeClient(); const resource = useAsyncResource((signal) => client.getGraph(signal), [client]);
  return <><PageHeader eyebrow="Relationships" title="Knowledge graph">Inspect explicit, versioned relationships between records.</PageHeader><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <div className="split"><section className="panel"><h2>Nodes</h2><ul className="clean-list">{resource.data.nodes.map((node) => <li key={node.recordId}><strong>{node.label}</strong><StatusPill value={node.reviewState} /></li>)}</ul></section><section className="panel"><h2>Edges</h2><ul className="clean-list">{resource.data.edges.map((edge) => <li key={edge.edgeId}><strong>{edge.relation.replaceAll("_", " ")}</strong><span>{edge.fromRecordId} → {edge.toRecordId}</span></li>)}</ul></section></div>}</AsyncPanel></>;
}

export function AssetsPage() {
  const client = useKnowledgeClient(); const resource = useAsyncResource((signal) => client.listAssets(signal), [client]);
  const [selected, setSelected] = useState(""); const [label, setLabel] = useState(""); const [selector, setSelector] = useState("");
  const [error, setError] = useState(""); const [message, setMessage] = useState("");
  async function create(event: FormEvent) { event.preventDefault(); setError(""); setMessage(""); const asset = resource.data?.items.find((item) => item.assetId === selected); if (!asset) return;
    try { await client.createRegion(asset.assetId, { label, selector }, asset.etag); setMessage("Region selector created."); setLabel(""); setSelector(""); resource.reload(); } catch (reason) { setError(reason instanceof Error ? reason.message : "Region creation failed."); }
  }
  return <><PageHeader eyebrow="Evidence" title="Assets and regions">Inspect immutable asset identities and attach explicit region selectors.</PageHeader><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <div className="split"><section className="panel"><h2>Assets</h2><ul className="clean-list">{resource.data.items.map((asset) => <li key={asset.assetId}><strong>{asset.bundlePath}</strong><span>{asset.mediaType} · {asset.roles.join(", ")} · {asset.regions.length} selectors</span></li>)}</ul></section><form className="panel form-grid" onSubmit={(event) => void create(event)}><h2 className="full">Add region selector</h2><label className="full">Asset<select required value={selected} onChange={(event) => setSelected(event.target.value)}><option value="">Select an asset</option>{resource.data.items.map((asset) => <option key={asset.assetId} value={asset.assetId}>{asset.bundlePath}</option>)}</select></label><label className="full">Label<input required value={label} onChange={(event) => setLabel(event.target.value)} /></label><label className="full">Selector<input required value={selector} placeholder="xywh=percent:10,20,30,40" onChange={(event) => setSelector(event.target.value)} /></label><button className="primary full">Create region selector</button><div className="full"><ActionMessage error={error} message={message} /></div></form></div>}</AsyncPanel></>;
}

export function RightsPage() {
  const client = useKnowledgeClient(); const resource = useAsyncResource((signal) => client.listRights(signal), [client]);
  const [drafts, setDrafts] = useState<Record<string, RightsDecision>>({}); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  async function save(recordId: string, rights: RightsPolicy, action: keyof RightsPolicy["permissions"]) { setError(""); setMessage(""); const key = `${rights.rightsId}:${action}`; const decision = drafts[key] ?? rights.permissions[action] ?? "denied";
    try { await client.updateRights(recordId, { ...rights, permissions: { ...rights.permissions, [action]: decision } }, rights.etag); setMessage(`Updated ${action.replaceAll("_", " ")} permission.`); resource.reload(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Rights update rejected."); }
  }
  return <><PageHeader eyebrow="Governance" title="Rights matrix">Every RightsAction has an explicit granted, denied, or unknown decision; omitted wire permissions display as denied.</PageHeader><ActionMessage error={error} message={message} /><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <section className="panel table-wrap"><table><caption>Configured rights policies</caption><thead><tr><th>Policy</th><th>Action</th><th>Decision</th><th>Rights holder</th><th>Save</th></tr></thead><tbody>{resource.data.items.map((row) => { const key = `${row.policy.rightsId}:${row.action}`; const editable = row.lifecycleState === "draft" && row.reviewState === "draft"; return <tr key={key}><th>{row.recordTitle}</th><td>{row.action.replaceAll("_", " ")}</td><td><select aria-label={`Decision for ${row.recordTitle} ${row.action}`} value={drafts[key] ?? row.decision} disabled={!editable} onChange={(event) => setDrafts((current) => ({ ...current, [key]: event.target.value as RightsDecision }))}><option value="granted">granted</option><option value="denied">denied</option><option value="unknown">unknown</option></select></td><td>{row.policy.rightsHolder ?? "Not recorded"}</td><td><button type="button" disabled={!editable} onClick={() => void save(row.recordId, row.policy, row.action)}>Save</button></td></tr>;})}</tbody></table></section>}</AsyncPanel></>;
}

export function ReviewsPage() {
  const client = useKnowledgeClient(); const resource = useAsyncResource((signal) => client.listReviews(signal), [client]);
  const [notes, setNotes] = useState<Record<string, string>>({}); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  async function decide(reviewId: string, etag: string, decision: "approved" | "rejected") { setError(""); setMessage("");
    try { await client.decideReview(reviewId, decision, etag, notes[reviewId] ?? ""); setMessage(`Review ${decision}.`); resource.reload(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Review decision failed."); }
  }
  return <><PageHeader eyebrow="Quality gate" title="Review queue">Approve or reject pending_review records with an auditable reason.</PageHeader><ActionMessage error={error} message={message} /><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <section className="card-grid">{resource.data.items.map((review) => <article className="panel" key={review.reviewId}><StatusPill value="pending_review" /><h2>{review.recordTitle}</h2><p>Submitted by {review.submittedBy} on {new Date(review.submittedAt).toLocaleString()}</p><label>Decision reason<textarea rows={3} value={notes[review.reviewId] ?? ""} onChange={(event) => setNotes((current) => ({ ...current, [review.reviewId]: event.target.value }))} /></label><div className="button-row"><button className="primary" onClick={() => void decide(review.reviewId, review.etag, "approved")}>Approve</button><button className="danger" onClick={() => void decide(review.reviewId, review.etag, "rejected")}>Reject</button></div></article>)}</section>}</AsyncPanel></>;
}

export function ConflictsPage() {
  const client = useKnowledgeClient(); const resource = useAsyncResource((signal) => client.listConflicts(signal), [client]);
  const [choices, setChoices] = useState<Record<string, string>>({}); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  async function resolve(conflictId: string, etag: string) { const superseding = choices[conflictId]; if (!superseding) return; setError(""); setMessage("");
    try { await client.resolveConflict(conflictId, superseding, etag); setMessage("Conflict resolved through explicit supersession."); resource.reload(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Conflict resolution failed."); }
  }
  return <><PageHeader eyebrow="Consistency" title="Conflicts and supersession">Choose which record supersedes the conflicting version.</PageHeader><ActionMessage error={error} message={message} /><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <section className="card-grid">{resource.data.items.map((conflict) => <article className="panel" key={conflict.conflictId}><StatusPill value={conflict.status} /><h2>{conflict.summary}</h2><fieldset><legend>Superseding record</legend>{conflict.recordIds.map((id) => <label className="radio" key={id}><input type="radio" name={conflict.conflictId} value={id} checked={choices[conflict.conflictId] === id} onChange={() => setChoices((current) => ({ ...current, [conflict.conflictId]: id }))} />{id}</label>)}</fieldset><button className="primary" disabled={!choices[conflict.conflictId]} onClick={() => void resolve(conflict.conflictId, conflict.etag)}>Resolve conflict</button></article>)}</section>}</AsyncPanel></>;
}

export function IndexPage() {
  const client = useKnowledgeClient(); const resource = useAsyncResource((signal) => client.getIndexStatus(signal), [client]); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  async function build() { setError(""); setMessage(""); try { const status = await client.startIndexBuild(crypto.randomUUID()); setMessage(`Build ${status.buildId ?? "requested"} started.`); resource.reload(); } catch (reason) { setError(reason instanceof Error ? reason.message : "Build failed."); } }
  async function activate() { if (!resource.data?.buildId) return; setError(""); setMessage(""); try { await client.activateIndex(resource.data.buildId, resource.data.etag); setMessage("Candidate revision activated."); resource.reload(); } catch (reason) { setError(reason instanceof Error ? reason.message : "Activation failed."); } }
  return <><PageHeader eyebrow="Search infrastructure" title="Index status">Build candidates separately, then activate a reviewed revision.</PageHeader><ActionMessage error={error} message={message} /><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <section className="panel"><div className="metric-grid"><article><span>State</span><StatusPill value={resource.data.state} /></article><article><span>Active revision</span><strong className="compact">{resource.data.activeRevision ?? "None"}</strong></article><article><span>Candidate</span><strong className="compact">{resource.data.candidateRevision ?? "None"}</strong></article><article><span>Indexed records</span><strong>{resource.data.indexedRecords}</strong></article></div><div className="button-row"><button onClick={() => void build()} disabled={resource.data.state === "building"}>Start build</button><button className="primary" onClick={() => void activate()} disabled={resource.data.state !== "ready" || !resource.data.buildId}>Activate candidate</button></div></section>}</AsyncPanel></>;
}
