import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { featureUnavailable, KnowledgeApiError } from "../api/client";
import { definitiveCreateRefusal } from "../api/errors";
import { validNormalizedBox } from "../api/mapping";
import { useKnowledgeClient } from "../api/context";
import { CONFLICT_TYPES, REFERENCE_ROLES, type ConflictItem, type ConflictType, type KnowledgeRecord, type NormalizedBox, type ReferenceRole, type RegionCreate, type RightsDecision, type RightsPolicy } from "../api/types";
import { AsyncPanel } from "../components/AsyncPanel";
import { PageHeader, StatusPill } from "../components/AppShell";
import { PageNavigation, usePageNavigation } from "../components/PageNavigation";
import { useAsyncResource } from "../hooks/useAsyncResource";

function ActionMessage({ error, message }: { error: string; message: string }) {
  return <>{error && <p role="alert" className="field-error">{error}</p>}{message && <p role="status" className="success">{message}</p>}</>;
}

function idsFromText(text: string): string[] { return text.split(/[\s,]+/u).filter(Boolean); }

function useCreateKey() {
  const attempt = useRef({ signature: "", key: "" });
  const getKey = (body: unknown) => {
    const signature = JSON.stringify(body);
    if (attempt.current.signature !== signature) attempt.current = { signature, key: crypto.randomUUID() };
    return attempt.current.key;
  };
  return { getKey, reset: () => { attempt.current = { signature: "", key: "" }; } };
}

function DisabledFeature({ name }: { name: string }) {
  return <p className="notice" role="status">{name} is disabled or unavailable in the current backend profile.</p>;
}

export function GraphPage() {
  const client = useKnowledgeClient(); const resource = useAsyncResource((signal) => client.getGraph(signal), [client]);
  return <><PageHeader eyebrow="Relationships" title="Knowledge graph">Inspect explicit, versioned relationships between records.</PageHeader><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <div className="split"><section className="panel"><h2>Nodes</h2><ul className="clean-list">{resource.data.nodes.map((node) => <li key={node.recordId}><strong>{node.label}</strong><StatusPill value={node.reviewState} /></li>)}</ul></section><section className="panel"><h2>Edges</h2><ul className="clean-list">{resource.data.edges.map((edge) => <li key={edge.edgeId}><strong>{edge.relation.replaceAll("_", " ")}</strong><span>{edge.fromRecordId} → {edge.toRecordId}</span></li>)}</ul></section></div>}</AsyncPanel></>;
}

export function AssetsPage() {
  const client = useKnowledgeClient(); const page = usePageNavigation();
  const resource = useAsyncResource((signal) => client.listAssets(signal, page.cursor), [client, page.cursor]);
  const [selected, setSelected] = useState("");
  const drafts = useRef(new Map<string, RegionDraft>()); const [, refreshDrafts] = useState({});
  const visibleAsset = resource.data?.items.some((asset) => asset.assetId === selected) ? selected : "";
  return <><PageHeader eyebrow="Evidence" title="Assets and regions">Inspect immutable asset identities and attach normalized box regions.</PageHeader><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <section className="panel"><label>Asset<select aria-label="Asset" value={visibleAsset} onChange={(event) => setSelected(event.target.value)}><option value="">Select an asset</option>{resource.data.items.map((asset) => <option key={asset.assetId} value={asset.assetId}>{asset.bundlePath}</option>)}</select></label>{!resource.data.items.length && <p>No assets are available.</p>}</section>}</AsyncPanel><PageNavigation page={page} nextCursor={resource.data?.nextCursor} loading={resource.loading} />{visibleAsset && !resource.loading && <AssetRegions key={visibleAsset} assetId={visibleAsset} drafts={drafts.current} onDraftChange={() => refreshDrafts({})} />}</>;
}

type RegionCoordinates = { x0: string; y0: string; x1: string; y1: string };
type RegionDraft = {
  label: string; role: ReferenceRole | ""; coordinates: RegionCoordinates; assertions: string; concepts: string;
  pending: boolean; disabled: boolean; error: string; message: string;
  completedKey: string | undefined;
  attempt: { current: Readonly<{ assetId: string; region: RegionCreate; assetEtag: string; idempotencyKey: string }> | null };
};

function AssetRegions({ assetId, drafts, onDraftChange }: { assetId: string; drafts: Map<string, RegionDraft>; onDraftChange: () => void }) {
  const client = useKnowledgeClient(); const [cursor, setCursor] = useState<string>();
  // Page ownership keeps the original tuple and in-flight state across keyed remounts.
  // Leaving the page abandons these drafts; no browser storage or authority is added.
  const draft: RegionDraft = drafts.get(assetId) ?? { label: "", role: "", coordinates: { x0: "", y0: "", x1: "", y1: "" }, assertions: "", concepts: "", pending: false, disabled: false, error: "", message: "", completedKey: undefined, attempt: { current: null } };
  drafts.set(assetId, draft);
  // A completion from an earlier mount also refreshes the currently displayed list.
  const resource = useAsyncResource((signal) => client.listRegions(assetId, signal, cursor), [client, assetId, cursor, draft.completedKey]);
  const { label, role, coordinates, assertions, concepts, pending, disabled, error, message, attempt } = draft;
  function update<Key extends keyof RegionDraft>(key: Key, value: RegionDraft[Key]) { draft[key] = value; onDraftChange(); }
  const setLabel = (value: string) => update("label", value); const setRole = (value: ReferenceRole | "") => update("role", value);
  const setAssertions = (value: string) => update("assertions", value); const setConcepts = (value: string) => update("concepts", value);
  const setPending = (value: boolean) => update("pending", value); const setDisabled = (value: boolean) => update("disabled", value);
  const setError = (value: string) => update("error", value); const setMessage = (value: string) => update("message", value);
  const setCoordinates = (change: (current: RegionCoordinates) => RegionCoordinates) => update("coordinates", change(draft.coordinates));
  async function create(event: FormEvent) {
    event.preventDefault(); if (draft.pending) return; setError(""); setMessage("");
    const geometry = Object.fromEntries(Object.entries(coordinates).map(([key, value]) => [key, value.trim() ? Number(value) : NaN])) as unknown as NormalizedBox;
    if (!validNormalizedBox(geometry)) { setError("Use finite coordinates between 0 and 1 with x0 < x1 and y0 < y1."); return; }
    if (!label.trim()) { setError("Enter a nonblank label."); return; }
    if (!role) { setError("Select a role."); return; }
    const region = { label: label.trim(), role, geometry, assertion_ids: idsFromText(assertions), concept_ids: idsFromText(concepts) };
    setPending(true);
    try {
      if (!attempt.current) {
        const asset = await client.getRecord(assetId);
        attempt.current = { assetId, region, assetEtag: asset.etag, idempotencyKey: crypto.randomUUID() };
      }
      const request = attempt.current;
      await client.createRegion(request.assetId, request.region, request.assetEtag, request.idempotencyKey);
      attempt.current = null;
      update("completedKey", request.idempotencyKey);
      setMessage("Region created. It remains subject to ordinary review."); setLabel(""); setCursor(undefined); resource.reload();
    } catch (reason) {
      if (reason instanceof KnowledgeApiError && definitiveCreateRefusal(reason.status, reason.code)) attempt.current = null;
      if (featureUnavailable(reason)) setDisabled(true);
      setError(reason instanceof Error ? reason.message : "Region creation failed.");
    }
    finally { setPending(false); }
  }
  if (disabled || featureUnavailable(resource.error)) return <DisabledFeature name="Asset regions" />;
  return <><ActionMessage error={error} message={message} /><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <section className="panel"><h2>Regions ({resource.data.total})</h2><ul className="clean-list">{resource.data.items.map((region) => <li key={region.regionId}><Link to={`/records/${encodeURIComponent(region.regionId)}`}>{region.label}</Link><span>{region.role} · {region.selector}</span><span>{region.stale ? "Stale asset pin" : "Current asset pin"} · {region.assetVersionId}</span><span>Assertions: {region.assertion_ids.join(", ") || "None"} · Concepts: {region.concept_ids.join(", ") || "None"}</span></li>)}</ul><div className="button-row"><button onClick={() => { setCursor(undefined); resource.reload(); }}>Refresh regions</button>{resource.data.nextCursor && <button onClick={() => setCursor(resource.data!.nextCursor!)}>Next regions</button>}</div></section>}</AsyncPanel>
    <form className="panel form-grid" onSubmit={(event) => void create(event)} onChange={() => { attempt.current = null; }}><h2 className="full">Add normalized box region</h2><fieldset className="full" disabled={pending || resource.loading || !!resource.error}><legend>Region details</legend><label>Label<input required value={label} onChange={(event) => setLabel(event.target.value)} /></label><label>Role<select aria-label="Role" required value={role} onChange={(event) => setRole(event.target.value as ReferenceRole)}><option value="">Select a role</option>{REFERENCE_ROLES.map((value) => <option key={value}>{value}</option>)}</select></label>{(["x0", "y0", "x1", "y1"] as const).map((key) => <label key={key}>{key}<input required type="number" min="0" max="1" step="any" value={coordinates[key]} onChange={(event) => setCoordinates((current) => ({ ...current, [key]: event.target.value }))} /></label>)}<label>Assertion IDs (optional)<textarea value={assertions} onChange={(event) => setAssertions(event.target.value)} /></label><label>Concept IDs (optional)<textarea value={concepts} onChange={(event) => setConcepts(event.target.value)} /></label><p>Separate IDs with commas or whitespace. The server validates links and configured area, count and payload limits.</p><button className="primary">Create region</button><button type="button" onClick={() => { attempt.current = null; setError(""); setMessage("Next create will use a fresh asset revision and key."); }}>Start a new attempt</button></fieldset></form></>;
}

export function RightsPage() {
  const client = useKnowledgeClient(); const page = usePageNavigation();
  const resource = useAsyncResource((signal) => client.listRights(signal, page.cursor), [client, page.cursor]);
  const [drafts, setDrafts] = useState<Record<string, RightsDecision>>({}); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  async function save(recordId: string, rights: RightsPolicy, action: keyof RightsPolicy["permissions"]) { setError(""); setMessage(""); const key = `${rights.rightsId}:${action}`; const decision = drafts[key] ?? rights.permissions[action] ?? "denied";
    const versionId = rights.permissions[action] === decision ? rights.versionId : crypto.randomUUID();
    try { await client.updateRights(recordId, { ...rights, versionId, permissions: { ...rights.permissions, [action]: decision } }, rights.etag); setMessage(`Updated ${action.replaceAll("_", " ")} permission.`); resource.reload(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Rights update rejected."); }
  }
  return <><PageHeader eyebrow="Governance" title="Rights matrix">Every RightsAction has an explicit granted, denied, or unknown decision; omitted wire permissions display as denied.</PageHeader><ActionMessage error={error} message={message} /><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <section className="panel table-wrap"><table><caption>Configured rights policies</caption><thead><tr><th>Policy</th><th>Action</th><th>Decision</th><th>Rights holder</th><th>Save</th></tr></thead><tbody>{resource.data.items.map((row) => { const key = `${row.policy.rightsId}:${row.action}`; const editable = row.lifecycleState === "draft" && row.reviewState === "draft"; return <tr key={key}><th>{row.recordTitle}</th><td>{row.action.replaceAll("_", " ")}</td><td><select aria-label={`Decision for ${row.recordTitle} ${row.action}`} value={drafts[key] ?? row.decision} disabled={!editable} onChange={(event) => setDrafts((current) => ({ ...current, [key]: event.target.value as RightsDecision }))}><option value="granted">granted</option><option value="denied">denied</option><option value="unknown">unknown</option></select></td><td>{row.policy.rightsHolder ?? "Not recorded"}</td><td><button type="button" disabled={!editable} onClick={() => void save(row.recordId, row.policy, row.action)}>Save</button></td></tr>;})}</tbody></table></section>}</AsyncPanel><PageNavigation page={page} nextCursor={resource.data?.nextCursor} loading={resource.loading} /></>;
}

export function ReviewsPage() {
  const client = useKnowledgeClient(); const page = usePageNavigation();
  const resource = useAsyncResource((signal) => client.listReviews(signal, page.cursor), [client, page.cursor]);
  const [notes, setNotes] = useState<Record<string, string>>({}); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  async function decide(reviewId: string, etag: string, decision: "approved" | "rejected") { setError(""); setMessage("");
    try { await client.decideReview(reviewId, decision, etag, notes[reviewId] ?? ""); setMessage(`Review ${decision}.`); page.reset(); resource.reload(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Review decision failed."); }
  }
  return <><PageHeader eyebrow="Quality gate" title="Review queue">Approve or reject pending_review records with an auditable reason.</PageHeader><ActionMessage error={error} message={message} /><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <section className="card-grid">{resource.data.items.map((review) => <article className="panel" key={review.reviewId}><StatusPill value="pending_review" /><h2>{review.recordTitle}</h2><p>Submitted by {review.submittedBy} on {new Date(review.submittedAt).toLocaleString()}</p><label>Decision reason<textarea rows={3} value={notes[review.reviewId] ?? ""} onChange={(event) => setNotes((current) => ({ ...current, [review.reviewId]: event.target.value }))} /></label><div className="button-row"><button className="primary" onClick={() => void decide(review.reviewId, review.etag, "approved")}>Approve</button><button className="danger" onClick={() => void decide(review.reviewId, review.etag, "rejected")}>Reject</button></div></article>)}</section>}</AsyncPanel><PageNavigation page={page} nextCursor={resource.data?.nextCursor} loading={resource.loading} /></>;
}

export function ConflictsPage() {
  const client = useKnowledgeClient(); const [cursor, setCursor] = useState<string>();
  const resource = useAsyncResource((signal) => client.listConflicts(signal, cursor), [client, cursor]);
  const [type, setType] = useState<ConflictType | "">(""); const [members, setMembers] = useState(""); const [summary, setSummary] = useState("");
  const [pins, setPins] = useState<KnowledgeRecord[]>([]); const [pending, setPending] = useState(false); const [disabled, setDisabled] = useState(false);
  const [error, setError] = useState(""); const [message, setMessage] = useState(""); const createKey = useCreateKey();
  const pinController = useRef<AbortController | null>(null);
  useEffect(() => () => { pinController.current?.abort(); }, []);
  function fail(reason: unknown) { if (featureUnavailable(reason)) setDisabled(true); setError(reason instanceof Error ? reason.message : "Conflict operation failed."); }
  async function pin() {
    pinController.current?.abort();
    const controller = new AbortController(); pinController.current = controller;
    const ids = idsFromText(members); setError(""); setMessage(""); setPins([]);
    if (ids.length < 2 || new Set(ids).size !== ids.length) { setError("Enter at least two unique, ordered member record IDs."); return; }
    setPending(true);
    try {
      const loaded: KnowledgeRecord[] = [];
      for (const id of ids) {
        if (controller.signal.aborted) return;
        loaded.push(await client.getRecord(id, controller.signal));
        if (controller.signal.aborted) return;
      }
      if (loaded.some((record) => record.kind === "asset_region" || record.kind === "conflict" || record.domain !== loaded[0]!.domain)) { setError("Members must be ordinary records in the same domain."); return; }
      setPins(loaded);
    } catch (reason) { if (!controller.signal.aborted) fail(reason); }
    finally { if (!controller.signal.aborted) setPending(false); }
  }
  async function register(event: FormEvent) {
    event.preventDefault(); if (pending || pins.length < 2 || !type) return; setError(""); setMessage("");
    if (!summary.trim()) { setError("Enter a nonblank summary."); return; }
    setPending(true);
    const body = { conflict_type: type, member_record_ids: pins.map((record) => record.recordId), member_version_ids: Object.fromEntries(pins.map((record) => [record.recordId, record.versionId])), summary: summary.trim() };
    try { await client.createConflict(body, pins[0]!.etag, createKey.getKey({ body, etag: pins[0]!.etag })); createKey.reset(); setMessage("Conflict registered with the displayed revision pins."); setPins([]); setMembers(""); setSummary(""); setCursor(undefined); resource.reload(); }
    catch (reason) { if (reason instanceof KnowledgeApiError && definitiveCreateRefusal(reason.status, reason.code)) createKey.reset(); fail(reason); } finally { setPending(false); }
  }
  const unavailable = disabled || featureUnavailable(resource.error);
  return <><PageHeader eyebrow="Consistency" title="Conflicts and supersession">Register pinned members, supersede losers with an active winner, or dismiss with a reason.</PageHeader>{unavailable ? <DisabledFeature name="Conflicts" /> : <><ActionMessage error={error} message={message} />
    <form className="panel form-grid" onSubmit={(event) => void register(event)}><h2 className="full">Register conflict</h2><fieldset className="full" disabled={pending || resource.loading || !!resource.error}><legend>Conflict details</legend><label>Conflict type<select aria-label="Conflict type" required value={type} onChange={(event) => setType(event.target.value as ConflictType)}><option value="">Select a type</option>{CONFLICT_TYPES.map((value) => <option key={value}>{value}</option>)}</select></label><label>Ordered member record IDs<textarea required value={members} onChange={(event) => { pinController.current?.abort(); setPending(false); setMembers(event.target.value); setPins([]); }} /></label><p>Enter at least two unique IDs, separated by commas or whitespace. The first member supplies the create precondition. Deployment limits are checked by the server.</p><button type="button" onClick={() => void pin()}>Load member pins</button><ol>{pins.map((record) => <li key={record.recordId}>{record.recordId} · {record.versionId} · {record.lifecycleState}</li>)}</ol><label>Summary<textarea required value={summary} onChange={(event) => setSummary(event.target.value)} /></label><button className="primary" disabled={pins.length < 2}>Register conflict</button></fieldset></form>
    <AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <><section className="card-grid">{resource.data.items.map((conflict) => <ConflictCard key={`${conflict.conflictId}:${conflict.etag}`} conflict={conflict} onChanged={resource.reload} onDisabled={() => setDisabled(true)} />)}</section><div className="button-row"><button onClick={() => { setCursor(undefined); resource.reload(); }}>Refresh conflicts</button>{resource.data.nextCursor && <button onClick={() => setCursor(resource.data!.nextCursor!)}>Next conflicts</button>}</div></>}</AsyncPanel></>}</>;
}

function ConflictCard({ conflict, onChanged, onDisabled }: { conflict: ConflictItem; onChanged: () => void; onDisabled: () => void }) {
  const client = useKnowledgeClient();
  const members = useAsyncResource(async (signal) => {
    if (conflict.status !== "open") return [];
    const loaded: KnowledgeRecord[] = [];
    for (const id of conflict.recordIds) loaded.push(await client.getRecord(id, signal));
    return loaded;
  }, [client, conflict]);
  const [winner, setWinner] = useState(""); const [reason, setReason] = useState(""); const [pending, setPending] = useState(false);
  const [error, setError] = useState(""); const [message, setMessage] = useState("");
  const allActiveCurrent = members.data?.length === conflict.recordIds.length && members.data.every((member) => member.lifecycleState === "active" && member.versionId === conflict.memberVersionIds[member.recordId]);
  async function decide(resolve: boolean) {
    if (pending || !reason.trim() || (resolve && (!winner || !allActiveCurrent))) return;
    setPending(true); setError(""); setMessage("");
    try {
      if (resolve) await client.resolveConflict(conflict.conflictId, winner, reason.trim(), conflict.etag);
      else await client.dismissConflict(conflict.conflictId, reason.trim(), conflict.etag);
      setMessage(resolve ? "Conflict resolved through explicit supersession." : "Conflict dismissed."); onChanged();
    } catch (failure) { if (featureUnavailable(failure)) onDisabled(); setError(failure instanceof Error ? failure.message : "Conflict decision failed."); }
    finally { setPending(false); }
  }
  return <article className="panel"><StatusPill value={conflict.status} /><h2>{conflict.summary}</h2><p>{conflict.conflictType}</p><ul>{conflict.recordIds.map((id) => <li key={id}>{id} · pinned {conflict.memberVersionIds[id]}</li>)}</ul>{conflict.resolution && <p>Winner: {conflict.resolution.winningRecordId} · {conflict.resolution.reason}</p>}{conflict.dismissalReason && <p>Dismissal: {conflict.dismissalReason}</p>}<ActionMessage error={error} message={message} />{conflict.status === "open" && <>
    <AsyncPanel loading={members.loading} error={members.error} retry={members.reload}>{members.data && <fieldset disabled={pending}><legend>Active winner</legend>{members.data.map((member) => { const stale = member.versionId !== conflict.memberVersionIds[member.recordId]; return <label className="radio" key={member.recordId}><input type="radio" name={conflict.conflictId} value={member.recordId} disabled={stale || member.lifecycleState !== "active"} checked={winner === member.recordId} onChange={() => setWinner(member.recordId)} />{member.recordId} · {member.lifecycleState}{stale ? " · stale pin" : " · current pin"}</label>; })}{!allActiveCurrent && <p>Supersession requires every pinned member to remain active and current. This conflict can still be dismissed.</p>}</fieldset>}</AsyncPanel>
    <label>Decision reason for {conflict.conflictId}<textarea required disabled={pending} value={reason} onChange={(event) => setReason(event.target.value)} /></label><div className="button-row"><button className="primary" disabled={pending || !winner || !reason.trim() || !allActiveCurrent} onClick={() => void decide(true)}>Resolve conflict</button><button disabled={pending || !reason.trim()} onClick={() => void decide(false)}>Dismiss conflict</button><button disabled={pending} onClick={onChanged}>Reload conflict</button></div></>}</article>;
}

export function IndexPage() {
  const client = useKnowledgeClient(); const resource = useAsyncResource((signal) => client.getIndexStatus(signal), [client]); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  async function build() { setError(""); setMessage(""); try { const status = await client.startIndexBuild(crypto.randomUUID()); setMessage(`Build ${status.buildId ?? "requested"} started.`); resource.reload(); } catch (reason) { setError(reason instanceof Error ? reason.message : "Build failed."); } }
  async function activate() { if (!resource.data?.buildId) return; setError(""); setMessage(""); try { await client.activateIndex(resource.data.buildId, resource.data.etag); setMessage("Candidate revision activated."); resource.reload(); } catch (reason) { setError(reason instanceof Error ? reason.message : "Activation failed."); } }
  return <><PageHeader eyebrow="Search infrastructure" title="Index status">Build candidates separately, then activate a reviewed revision.</PageHeader><ActionMessage error={error} message={message} /><AsyncPanel loading={resource.loading} error={resource.error} retry={resource.reload}>{resource.data && <section className="panel"><div className="metric-grid"><article><span>State</span><StatusPill value={resource.data.state} /></article><article><span>Active revision</span><strong className="compact">{resource.data.activeRevision ?? "None"}</strong></article><article><span>Candidate</span><strong className="compact">{resource.data.candidateRevision ?? "None"}</strong></article><article><span>Indexed records</span><strong>{resource.data.indexedRecords}</strong></article></div><div className="button-row"><button onClick={() => void build()} disabled={resource.data.state === "building"}>Start build</button><button className="primary" onClick={() => void activate()} disabled={resource.data.state !== "ready" || !resource.data.buildId}>Activate candidate</button></div></section>}</AsyncPanel></>;
}
