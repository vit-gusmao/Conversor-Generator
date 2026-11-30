/**
 * Client-side queue of documents waiting to be uploaded.
 *
 * The queue is intentionally unbounded: the product has no per-batch file
 * limit, only the client-side transfer concurrency limit in
 * `@/services/transfer`. Metadata (never the `File` bytes) is mirrored to
 * IndexedDB so a reload keeps the list; items without bytes become
 * `needs_reselection`.
 */

import { create } from 'zustand';
import type { ConversionOptionsV2, ConversionOptionsV3 } from '@pdf2x/contracts';
import { defaultConversionOptions, defaultSpreadsheetOptions } from '@pdf2x/contracts';
import { documentKindFromName } from '@/lib/validate-file';
import {
  loadPersistedUploads,
  savePersistedUploads,
  type PersistedUploadItem,
  type PersistedUploadState,
} from '@/lib/upload-persistence';

export type UploadItemState = PersistedUploadState;

export type UploadItemKind = 'pdf' | 'image' | 'spreadsheet';

export interface UploadItem {
  clientItemId: string;
  file?: File;
  filename: string;
  size: number;
  kind: UploadItemKind;
  options: ConversionOptionsV2 | ConversionOptionsV3;
  state: UploadItemState;
  uploadId?: string;
  conversionId?: string;
  uploadedBytes?: number;
  error?: string;
}

export type UploadItemPatch = Partial<Omit<UploadItem, 'clientItemId'>>;

interface UploadQueueState {
  items: UploadItem[];
  hydrated: boolean;
  enqueueFiles: (files: File[], defaults: ConversionOptionsV2, spreadsheetDefaults?: ConversionOptionsV3) => void;
  setOptionsForQueued: (defaults: ConversionOptionsV2, spreadsheetDefaults?: ConversionOptionsV3) => void;
  setFile: (clientItemId: string, file: File) => void;
  reorderItems: (sourceId: string, targetId: string) => void;
  removeItem: (clientItemId: string) => void;
  setItemState: (clientItemId: string, patch: UploadItemPatch) => void;
  clearFinished: () => void;
  reset: () => void;
  hydrate: () => Promise<void>;
}

let fallbackCounter = 0;

/** Stable client-side identity, generated once per file. */
function newClientItemId(): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID();
    }
  } catch {
    // ignore
  }
  fallbackCounter += 1;
  return `item-${Date.now().toString(36)}-${fallbackCounter.toString(36)}-${Math.random()
    .toString(36)
    .slice(2, 8)}`;
}

function kindFromName(name: string): UploadItemKind {
  // P6-A3: one shared rule with the pre-upload validator, so a spreadsheet
  // keeps its kind instead of degrading to "image".
  return documentKindFromName(name);
}

function cloneOptions(options: ConversionOptionsV2): ConversionOptionsV2;
function cloneOptions(options: ConversionOptionsV3): ConversionOptionsV3;
function cloneOptions(options: ConversionOptionsV2 | ConversionOptionsV3): ConversionOptionsV2 | ConversionOptionsV3;
function cloneOptions(options: ConversionOptionsV2 | ConversionOptionsV3): ConversionOptionsV2 | ConversionOptionsV3 {
  return {
    schema_version: options.schema_version,
    target_formats: [...options.target_formats],
    ocr: { ...options.ocr, languages: [...options.ocr.languages] },
    text: { ...options.text },
    csv: { ...options.csv, table_ids: options.csv.table_ids ? [...options.csv.table_ids] : null },
    ...(options.schema_version === 3 ? { spreadsheet: { ...options.spreadsheet, sheet_names: options.spreadsheet.sheet_names ? [...options.spreadsheet.sheet_names] : null } } : {}),
  } as ConversionOptionsV2 | ConversionOptionsV3;
}

function optionsForKind(
  defaults: ConversionOptionsV2,
  kind: UploadItemKind,
  spreadsheetDefaults?: ConversionOptionsV3,
): ConversionOptionsV2 | ConversionOptionsV3 {
  const base = cloneOptions(defaults ?? defaultConversionOptions('pdf'));
  // An image can only be delivered as TXT; asking for xlsx/csv is a 400.
  if (kind === 'image') return { ...base, target_formats: ['txt'] };
  // A spreadsheet keeps the spreadsheet formats (fields_* join the menu in P2).
  if (kind === 'spreadsheet') {
    const sheet = cloneOptions(spreadsheetDefaults ?? defaultSpreadsheetOptions());
    return { ...sheet, ...base, schema_version: 3, target_formats: ['xlsx', 'txt', 'csv'], spreadsheet: sheet.spreadsheet };
  }
  return base;
}

function metadataOf(items: readonly UploadItem[]): PersistedUploadItem[] {
  return items.map((item) => ({
    clientItemId: item.clientItemId,
    filename: item.filename,
    size: item.size,
    kind: item.kind,
    options: item.options,
    state: item.state,
    uploadId: item.uploadId,
    conversionId: item.conversionId,
    uploadedBytes: item.uploadedBytes,
  }));
}

function persist(items: readonly UploadItem[]): void {
  savePersistedUploads(metadataOf(items));
}

// A reset (or a new queue) supersedes an in-flight hydration.
let hydrationGeneration = 0;

export const useUploadQueue = create<UploadQueueState>((set, get) => ({
  items: [],
  hydrated: false,

  enqueueFiles: (files, defaults, spreadsheetDefaults) => {
    if (!files || files.length === 0) return;
    const added: UploadItem[] = files.map((file) => {
      const kind = kindFromName(file.name);
      return {
        clientItemId: newClientItemId(),
        file,
        filename: file.name,
        size: file.size,
        kind,
        options: optionsForKind(defaults, kind, spreadsheetDefaults),
        state: 'queued',
      };
    });
    set((state) => ({ items: [...state.items, ...added] }));
    persist(get().items);
  },

  setOptionsForQueued: (defaults, spreadsheetDefaults) => {
    set((state) => ({
      items: state.items.map((item) =>
        ['queued', 'failed', 'cancelled', 'needs_reselection'].includes(item.state)
          ? { ...item, options: optionsForKind(defaults, item.kind, spreadsheetDefaults) }
          : item,
      ),
    }));
    persist(get().items);
  },

  setFile: (clientItemId, file) => {
    const kind = kindFromName(file.name);
    set((state) => ({
      items: state.items.map((item) =>
        item.clientItemId === clientItemId
          ? {
              ...item,
              file,
              filename: file.name,
              size: file.size,
              kind,
              options: kind === item.kind
                ? cloneOptions(item.options)
                : optionsForKind(defaultConversionOptions('pdf'), kind),
              state: 'queued',
              uploadedBytes: undefined,
              error: undefined,
            }
          : item,
      ),
    }));
    persist(get().items);
  },

  reorderItems: (sourceId, targetId) => {
    if (sourceId === targetId) return;
    set((state) => {
      const source = state.items.findIndex((item) => item.clientItemId === sourceId);
      const target = state.items.findIndex((item) => item.clientItemId === targetId);
      if (source < 0 || target < 0) return state;
      const items = [...state.items];
      const [moved] = items.splice(source, 1);
      if (!moved) return state;
      items.splice(target, 0, moved);
      persist(items);
      return { items };
    });
  },

  removeItem: (clientItemId) => {
    set((state) => ({
      items: state.items.filter((item) => item.clientItemId !== clientItemId),
    }));
    persist(get().items);
  },

  setItemState: (clientItemId, patch) => {
    set((state) => ({
      items: state.items.map((item) => {
        if (item.clientItemId !== clientItemId) return item;
        const next: UploadItem = { ...item, ...patch };
        // A successful transition should not keep a stale error visible.
        if (patch.state && patch.state !== 'failed' && patch.error === undefined) {
          next.error = undefined;
        }
        return next;
      }),
    }));
    // Byte-progress updates arrive once per part; persisting each one would
    // hammer IndexedDB while a large document streams. Lifecycle transitions
    // (state, uploadId, conversionId) are still persisted immediately.
    const progressOnly = Object.keys(patch).length === 1 && 'uploadedBytes' in patch;
    if (!progressOnly) persist(get().items);
  },

  clearFinished: () => {
    set((state) => ({
      items: state.items.filter((item) => item.state !== 'uploaded' && item.state !== 'cancelled'),
    }));
    persist(get().items);
  },

  reset: () => {
    hydrationGeneration += 1;
    set({ items: [], hydrated: true });
    persist([]);
  },

  hydrate: async () => {
    const generation = hydrationGeneration;
    const persisted = await loadPersistedUploads();
    if (generation !== hydrationGeneration) return;

    set((state) => {
      const known = new Set(state.items.map((item) => item.clientItemId));
      const restored: UploadItem[] = persisted
        .filter((item) => !known.has(item.clientItemId))
        .map((item) => ({
          clientItemId: item.clientItemId,
          filename: item.filename,
          size: item.size,
          kind: item.kind,
          options: item.options,
          state:
            item.state === 'uploading' || item.state === 'queued'
              ? 'needs_reselection'
              : item.state,
          uploadId: item.uploadId,
          conversionId: item.conversionId,
          uploadedBytes: item.uploadedBytes,
        }));
      return { items: [...state.items, ...restored], hydrated: true };
    });
    persist(get().items);
  },
}));

// Hydrate once when the module loads in a browser. jsdom has no IndexedDB, so
// unit tests are unaffected.
if (typeof indexedDB !== 'undefined') {
  void useUploadQueue.getState().hydrate();
}
