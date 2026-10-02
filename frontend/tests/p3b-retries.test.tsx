import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { App } from '../src/App';
import { KnowledgeApiError } from '../src/api/client';
import type { AssetRegion, KnowledgeClient, KnowledgeRecord } from '../src/api/types';
import type { RuntimeConfig } from '../src/config/runtime';
import { createFakeClient } from '../src/testing/fakeClient';

const config: RuntimeConfig = { schemaVersion: 'curator-runtime-v1', apiBasePath: '/knowledge-v1', gatewayRequired: true, maxPayloadBytes: 4096, requestTimeoutMs: 1000, pageSize: 7, retrievalDefaultLimit: 3, retrievalMaxLimit: 8, features: { assetRegions: true, conflicts: true, index: true, retrieval: true, bundles: true, auditHistory: true } };
function show(path: string, client: KnowledgeClient) { window.history.pushState({}, '', path); return render(<App config={config} client={client} />); }
async function fillRegion(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(await screen.findByLabelText('Asset'), 'asset-1');
  await screen.findByRole('heading', { name: /Regions \(/ });
  await user.type(screen.getByLabelText('Label'), 'Retry badge');
  await user.selectOptions(screen.getByLabelText('Role'), 'component_evidence');
  for (const [name, value] of [['x0', '0.1'], ['y0', '0.2'], ['x1', '0.4'], ['y1', '0.6']]) await user.type(screen.getByLabelText(name!), value!);
}

it('asset switch retains exact committed request', async () => {
  const base = createFakeClient(); const firstAsset = await base.getRecord('asset-1');
  const assets = await base.listAssets();
  const getRecord = vi.fn().mockResolvedValueOnce(firstAsset).mockResolvedValue({ ...firstAsset, versionId: 'new-head', etag: '"new-head"' });
  const committed = new Map<string, AssetRegion>();
  const createRegion = vi.fn<KnowledgeClient['createRegion']>(async (id, body, etag, key) => {
    const replay = committed.get(key); if (replay) return replay;
    const result = await base.createRegion(id, body, etag, key); committed.set(key, result);
    if (committed.size === 1) throw new KnowledgeApiError('Lost response', 504, 'request_timeout');
    return result;
  });
  const client = createFakeClient({ getRecord, createRegion, listAssets: async () => ({ ...assets, total: 2, items: [...assets.items, { ...assets.items[0]!, assetId: 'asset-2', bundlePath: 'assets/second.webp' }] }) });
  const user = userEvent.setup(); show('/assets', client); await fillRegion(user);
  await user.click(screen.getByRole('button', { name: 'Create region' })); await screen.findByRole('alert');
  await user.selectOptions(screen.getByLabelText('Asset'), 'asset-2');
  expect(screen.getByLabelText('Label')).toHaveValue('');
  await user.selectOptions(screen.getByLabelText('Asset'), 'asset-1');
  expect(screen.getByLabelText('Label')).toHaveValue('Retry badge');
  await waitFor(() => expect(screen.getByRole('button', { name: 'Create region' })).toBeEnabled());
  await user.click(screen.getByRole('button', { name: 'Create region' })); await screen.findByText(/Region created\./);
  expect(createRegion.mock.calls[1]).toEqual(createRegion.mock.calls[0]);
  expect(createRegion.mock.calls[1]![1]).toBe(createRegion.mock.calls[0]![1]);
  expect(getRecord).toHaveBeenCalledTimes(1); expect(committed.size).toBe(1);
});

it('asset switch preserves in flight admission and completion', async () => {
  const base = createFakeClient(); const asset = await base.getRecord('asset-1');
  let release!: (record: KnowledgeRecord) => void;
  const blocked = new Promise<KnowledgeRecord>((resolve) => { release = resolve; });
  const getRecord = vi.fn().mockReturnValue(blocked);
  const createRegion = vi.fn<KnowledgeClient['createRegion']>((...args) => base.createRegion(...args));
  const user = userEvent.setup(); show('/assets', createFakeClient({ getRecord, createRegion, listRegions: (...args) => base.listRegions(...args) })); await fillRegion(user);
  await user.click(screen.getByRole('button', { name: 'Create region' }));
  await user.selectOptions(screen.getByLabelText('Asset'), '');
  await user.selectOptions(screen.getByLabelText('Asset'), 'asset-1');
  expect(screen.getByRole('button', { name: 'Create region' })).toBeDisabled();
  await act(async () => { release(asset); await blocked; });
  await screen.findByText(/Region created\./);
  await screen.findByText('Retry badge');
  expect(screen.getByLabelText('Label')).toHaveValue('');
  expect(getRecord).toHaveBeenCalledTimes(1); expect(createRegion).toHaveBeenCalledTimes(1);
});

it.each([true, false])('conflict create rotates key only after definitive refusal %s', async (definitive) => {
  const base = createFakeClient();
  const failure = definitive ? new KnowledgeApiError('Refused', 422, 'invalid_request') : new KnowledgeApiError('Uncertain', 503, 'internal_error');
  const createConflict = vi.fn<KnowledgeClient['createConflict']>().mockRejectedValueOnce(failure).mockImplementation((...args) => base.createConflict(...args));
  const user = userEvent.setup(); show('/conflicts', createFakeClient({ createConflict }));
  await user.type(await screen.findByLabelText('Ordered member record IDs'), 'member-1 member-2');
  await user.selectOptions(screen.getByLabelText('Conflict type'), 'identity');
  await user.type(screen.getByLabelText('Summary'), 'Identity conflict');
  await user.click(screen.getByRole('button', { name: 'Load member pins' }));
  await screen.findByText('member-1 · member-1-v1 · active');
  await user.click(screen.getByRole('button', { name: 'Register conflict' })); await screen.findByRole('alert');
  await user.click(screen.getByRole('button', { name: 'Register conflict' })); await screen.findByText(/Conflict registered/);
  const first = createConflict.mock.calls[0]!; const second = createConflict.mock.calls[1]!;
  expect(second[0]).toEqual(first[0]); expect(second[1]).toBe(first[1]);
  if (definitive) expect(second[2]).not.toBe(first[2]); else expect(second[2]).toBe(first[2]);
});
