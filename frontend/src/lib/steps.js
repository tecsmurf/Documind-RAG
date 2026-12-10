export const STEPS = [
  { key: 'uploading', label: 'Uploading', detail: 'Sending your file' },
  { key: 'extracting', label: 'Extracting', detail: 'Reading pages' },
  { key: 'chunking', label: 'Chunking', detail: 'Splitting into passages' },
  { key: 'embedding', label: 'Embedding', detail: 'Understanding passages' },
  { key: 'indexing', label: 'Indexing', detail: 'Saving to your library' },
  { key: 'ready', label: 'Ready', detail: 'Ready for questions' },
];

// Fallback progress per stage when the server has not reported a number yet.
const STAGE_PROGRESS = { uploading: 2, extracting: 5, chunking: 12, embedding: 15, indexing: 96, ready: 100 };

export function stepIndex(stage) {
  const i = STEPS.findIndex((s) => s.key === stage);
  return i === -1 ? 0 : i;
}

/** One 0-100 number for the whole pipeline. Never moves backwards within a stage. */
export function overallProgress(stage, serverProgress, uploadProgress) {
  if (stage === 'uploading' && uploadProgress != null) return Math.max(1, Math.round(uploadProgress * 0.02));
  const base = STAGE_PROGRESS[stage] ?? 0;
  const value = Number.isFinite(serverProgress) ? Math.max(base, serverProgress) : base;
  return Math.min(100, Math.max(0, Math.round(value)));
}
