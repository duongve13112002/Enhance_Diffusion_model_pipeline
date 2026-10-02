import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { App } from '../src/App';
import { HttpKnowledgeClient, KnowledgeApiError } from '../src/api/client';
import { refusalMessage } from '../src/api/errors';
import { createFakeClient } from '../src/testing/fakeClient';
import type { AssetRegion, KnowledgeClient, KnowledgeRecord } from '../src/api/types';
import type { RuntimeConfig } from '../src/config/runtime';

const config: RuntimeConfig = { schemaVersion: 'curator-runtime-v1', apiBasePath: '/knowledge-v1', gatewayRequired: true, maxPayloadBytes: 4096, requestTimeoutMs: 1000, pageSize: 7, retrievalDefaultLimit: 3, retrievalMaxLimit: 8, features: { assetRegions: true, conflicts: true, index: true, retrieval: true, bundles: true, auditHistory: true } };
function show(path: string, client: KnowledgeClient) { window.history.pushState({}, '', path); return render(<App config={config} client={client} />); }
async function fillRegion(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(await screen.findByLabelText('Asset'), 'asset-1');
  await screen.findByRole('heading', { name: /Regions \(/ });
  await user.type(screen.getByLabelText('Label'), 'Retry badge');
  await user.selectOptions(screen.getByLabelText('Role'), 'component_evidence');
  for (const [name, value] of [['x0', '0.1'], ['y0', '0.2'], ['x1', '0.4'], ['y1', '0.6']]) await user.type(screen.getByLabelText(name!), value!);
}

it('retry committed region after asset moves', async () => {
  const base = createFakeClient(); const firstAsset = await base.getRecord('asset-1');
  const getRecord = vi.fn().mockResolvedValueOnce(firstAsset).mockResolvedValue({ ...firstAsset, versionId: 'asset-head-v2', etag: '"asset-2"' });
  const committed = new Map<string, AssetRegion>();
  const createRegion = vi.fn<KnowledgeClient['createRegion']>(async (id, body, etag, key) => {
    const replay = committed.get(key); if (replay) { expect(etag).toBe(firstAsset.etag); expect(body).toEqual(createRegion.mock.calls[0]![1]); return replay; }
    const created = { ...body, assetId: id, assetVersionId: etag === firstAsset.etag ? firstAsset.versionId : 'asset-head-v2', assetSha256: 'b'.repeat(64), regionId: 'region-' + (committed.size + 1), selector: 'box:0.1,0.2,0.4,0.6', stale: false, etag: '"region"' };
    committed.set(key, created);
    if (committed.size === 1) throw new KnowledgeApiError('Knowledge service request was cancelled or timed out.', 504, 'request_timeout');
    return created;
  });
  const client = createFakeClient({ getRecord, createRegion, listRegions: async () => ({ items: [...committed.values()], total: committed.size, nextCursor: null }) });
  const user = userEvent.setup(); show('/assets', client); await fillRegion(user);
  await user.click(screen.getByRole('button', { name: 'Create region' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('timed out');
  await user.click(screen.getByRole('button', { name: 'Create region' }));
  await screen.findByText(/Region created\./);
  expect(createRegion.mock.calls[1]![3]).toBe(createRegion.mock.calls[0]![3]);
  expect(createRegion.mock.calls[1]![2]).toBe(createRegion.mock.calls[0]![2]);
  expect(committed.size).toBe(1);
  expect(getRecord).toHaveBeenCalledTimes(1);
  expect(createRegion.mock.calls[1]![1]).toBe(createRegion.mock.calls[0]![1]);
});

it.each([
  new TypeError('Network unavailable'),
  new KnowledgeApiError('Service failed', 503, 'internal_error'),
  new KnowledgeApiError('Unknown reply', 409, 'unknown_code'),
  new KnowledgeApiError('Response exceeds limit', 413, 'response_too_large'),
])('retains the exact tuple after ambiguous failure %s', async (failure) => {
  const base = createFakeClient(); const getRecord = vi.fn<KnowledgeClient['getRecord']>((id) => base.getRecord(id));
  const createRegion = vi.fn<KnowledgeClient['createRegion']>().mockRejectedValueOnce(failure).mockImplementation((id, body, etag, key) => base.createRegion(id, body, etag, key));
  const user = userEvent.setup(); show('/assets', createFakeClient({ getRecord, createRegion })); await fillRegion(user);
  await user.click(screen.getByRole('button', { name: 'Create region' })); await screen.findByRole('alert');
  await user.click(screen.getByRole('button', { name: 'Create region' })); await screen.findByText(/Region created\./);
  expect(getRecord).toHaveBeenCalledTimes(1); expect(createRegion.mock.calls[1]).toEqual(createRegion.mock.calls[0]);
});

it.each(['edit', 'explicit', 'success'] as const)('uses a fresh key and head after %s clears the attempt', async (action) => {
  const base = createFakeClient(); const original = await base.getRecord('asset-1');
  const getRecord = vi.fn().mockResolvedValueOnce(original).mockResolvedValue({ ...original, versionId: 'asset-head-v2', etag: '"asset-2"' });
  const createRegion = vi.fn<KnowledgeClient['createRegion']>().mockImplementation((id, body, etag, key) => base.createRegion(id, body, etag, key));
  if (action !== 'success') createRegion.mockRejectedValueOnce(new KnowledgeApiError('Timed out', 504, 'request_timeout'));
  const user = userEvent.setup(); show('/assets', createFakeClient({ getRecord, createRegion })); await fillRegion(user);
  await user.click(screen.getByRole('button', { name: 'Create region' }));
  if (action === 'success') { await screen.findByText(/Region created\./); await user.type(screen.getByLabelText('Label'), 'Retry badge'); }
  else {
    await screen.findByRole('alert');
    if (action === 'edit') { await user.type(screen.getByLabelText('Concept IDs (optional)'), 'concept-1'); await user.clear(screen.getByLabelText('Concept IDs (optional)')); }
    else await user.click(screen.getByRole('button', { name: 'Start a new attempt' }));
  }
  await user.click(screen.getByRole('button', { name: 'Create region' })); await screen.findByText(/Region created\./);
  expect(getRecord).toHaveBeenCalledTimes(2);
  expect(createRegion.mock.calls[1]![3]).not.toBe(createRegion.mock.calls[0]![3]);
  expect(createRegion.mock.calls[1]![2]).toBe('"asset-2"');
});

it('pin fetch stops when curator leaves', async () => {
  const base = createFakeClient(); let release!: (record: KnowledgeRecord) => void;
  const blocked = new Promise<KnowledgeRecord>((resolve) => { release = resolve; });
  const getRecord = vi.fn<KnowledgeClient['getRecord']>((id) => id === 'member-1' ? blocked : base.getRecord(id));
  const user = userEvent.setup(); const view = show('/conflicts', createFakeClient({ getRecord, listConflicts: async () => ({ items: [], total: 0, nextCursor: null }) }));
  await screen.findByRole('button', { name: 'Load member pins' });
  await user.type(screen.getByLabelText('Ordered member record IDs'), 'member-1 member-2 member-3');
  await user.click(screen.getByRole('button', { name: 'Load member pins' }));
  expect(getRecord).toHaveBeenCalledTimes(1); const signal = getRecord.mock.calls[0]![1]; expect(signal).toBeInstanceOf(AbortSignal);
  view.unmount(); expect(signal!.aborted).toBe(true);
  await act(async () => { release(await base.getRecord('member-1')); });
  expect(getRecord).toHaveBeenCalledTimes(1);
});

it('feature and refusal paths', async () => {
  const client = createFakeClient({ createRegion: vi.fn().mockRejectedValue(new KnowledgeApiError(refusalMessage(404, 'not_found'), 404, 'not_found')) });
  const user = userEvent.setup(); show('/assets', client); await fillRegion(user);
  await user.click(screen.getByRole('button', { name: 'Create region' }));
  expect(await screen.findByText(/Asset regions is disabled/)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Create region' })).not.toBeInTheDocument();
});

it('conflict decision refusal and gate', async () => {
  const resolveConflict = vi.fn().mockRejectedValueOnce(new KnowledgeApiError(refusalMessage(409, 'conflict_loser_referenced'), 409, 'conflict_loser_referenced')).mockRejectedValueOnce(new KnowledgeApiError(refusalMessage(404, 'not_found'), 404, 'not_found'));
  const user = userEvent.setup(); show('/conflicts', createFakeClient({ resolveConflict }));
  await user.click(await screen.findByRole('radio', { name: /member-3 · active/ }));
  await user.type(screen.getByLabelText('Decision reason for conflict-1'), 'Retire invalid member');
  await user.click(screen.getByRole('button', { name: 'Resolve conflict' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('references a losing');
  expect(screen.getByLabelText('Decision reason for conflict-1')).toHaveValue('Retire invalid member');
  await user.click(screen.getByRole('button', { name: 'Resolve conflict' }));
  expect(await screen.findByText(/Conflicts is disabled/)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Resolve conflict' })).not.toBeInTheDocument();
});

it('freeze open conflict uses local text', async () => {
  const base = createFakeClient(); const fetcher = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ error: { code: 'open_conflict', message: '<script>PRIVATE TOKEN</script>' } }), { status: 409 }));
  const http = new HttpKnowledgeClient(config, fetcher);
  const client = createFakeClient({ freezeBundle: (result, ids, key) => http.freezeBundle(result, ids, key) });
  const user = userEvent.setup(); show('/retrieval', client);
  await user.type(screen.getByLabelText('Requirement ID'), 'r'); await user.type(screen.getByLabelText('Query'), 'q');
  await user.click(screen.getByRole('button', { name: 'Run retrieval' }));
  await screen.findByRole('heading', { name: 'Candidates' });
  await user.click(screen.getByRole('button', { name: 'Freeze selected bundle' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('open conflict');
  expect(document.body.textContent).not.toContain('PRIVATE');
  expect(screen.queryByText(/Bundle .* frozen/)).not.toBeInTheDocument();
  expect(new Headers(fetcher.mock.calls[0]![1]!.headers).get('Idempotency-Key')).toBeTruthy();
  expect(await base.getDashboard()).toBeTruthy();
});

it('regions and conflicts pagination', async () => {
  const base = createFakeClient(); const conflict = (await base.listConflicts()).items[0]!;
  const listConflicts = vi.fn<KnowledgeClient['listConflicts']>(async (_signal, cursor) => ({ items: [{ ...conflict, summary: cursor ? 'Second page' : 'First page' }], total: 2, nextCursor: cursor ? null : '7' }));
  const user = userEvent.setup(); show('/conflicts', createFakeClient({ listConflicts }));
  await screen.findByRole('heading', { name: 'First page' }); await user.click(screen.getByRole('button', { name: 'Next conflicts' }));
  await screen.findByRole('heading', { name: 'Second page' }); expect(listConflicts.mock.calls.at(-1)![1]).toBe('7');
  await user.click(screen.getByRole('button', { name: 'Refresh conflicts' })); await screen.findByRole('heading', { name: 'First page' });
  await user.click(screen.getByRole('link', { name: 'Dashboard' }));
  expect(within((await screen.findByText('Open conflicts')).parentElement!).getByText('1')).toBeInTheDocument();
  await waitFor(() => expect(listConflicts).toHaveBeenCalledTimes(3));
});

it('region pagination and missing asset are distinct from gate', async () => {
  const base = createFakeClient();
  const sample: AssetRegion = { regionId: 'r1', assetId: 'asset-1', assetVersionId: 'v1', assetSha256: 'a'.repeat(64), label: 'First region', role: 'component_evidence', geometry: { x0: 0, y0: 0, x1: 1, y1: 1 }, selector: 'box:0.0,0.0,1.0,1.0', assertion_ids: [], concept_ids: [], stale: false, etag: '"r1"' };
  const listRegions = vi.fn<KnowledgeClient['listRegions']>(async (_id, _signal, cursor) => ({ items: [{ ...sample, label: cursor ? 'Second region' : 'First region' }], total: 2, nextCursor: cursor ? null : '7' }));
  const user = userEvent.setup(); show('/assets', createFakeClient({ listRegions }));
  await user.selectOptions(await screen.findByLabelText('Asset'), 'asset-1');
  await screen.findByText('First region'); await user.click(screen.getByRole('button', { name: 'Next regions' }));
  await screen.findByText('Second region'); expect(listRegions.mock.calls.at(-1)![2]).toBe('7');
  await user.click(screen.getByRole('button', { name: 'Refresh regions' })); await screen.findByText('First region');
  listRegions.mockRejectedValueOnce(new KnowledgeApiError(refusalMessage(404, 'asset_not_found'), 404, 'asset_not_found'));
  await user.click(screen.getByRole('button', { name: 'Refresh regions' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('no longer exists');
  expect(screen.queryByText(/Asset regions is disabled/)).not.toBeInTheDocument();
  expect(await base.getDashboard()).toBeTruthy();
});

it('missing review refusal has specific local message', async () => {
  const fetcher = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ error: { code: 'review_not_found', message: 'Review item was not found. PRIVATE' } }), { status: 404 }));
  const error = await new HttpKnowledgeClient(config, fetcher).decideReview('missing-review', 'approved', '"review-etag"', 'Reviewed').catch((value: unknown) => value);
  expect((error as Error).message).not.toContain('PRIVATE');
  expect((error as Error).message).not.toContain('feature is disabled');
});
