import { useCallback, useEffect, useRef, useState } from 'react';
import { docsAPI, errorMessage } from '../api/client';

const POLL_MS = 2000;

/**
 * Document library state, always mirroring the backend. While any document is
 * `processing`, the list is polled so stages and chunk counts are real values.
 */
export function useDocuments() {
  const [documents, setDocuments] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [uploads, setUploads] = useState([]); // in-flight HTTP uploads (before the server has a row)
  const timer = useRef(null);
  // Files from this session, so Retry can re-send them without asking the user to pick again.
  const files = useRef(new Map()); // key -> File (failed browser uploads)
  const docFiles = useRef(new Map()); // document id -> File

  const refresh = useCallback(async () => {
    try {
      const res = await docsAPI.list();
      setDocuments(res.data);
      setLoadError('');
      return res.data;
    } catch (err) {
      setLoadError(errorMessage(err, 'Could not load your documents.'));
      return null;
    } finally {
      setLoaded(true);
    }
  }, []);

  useEffect(() => {
    void Promise.resolve().then(refresh);
  }, [refresh]);

  const processing = documents.some((d) => d.status === 'processing');
  useEffect(() => {
    if (!processing) return undefined;
    timer.current = setTimeout(refresh, POLL_MS);
    return () => clearTimeout(timer.current);
  }, [processing, documents, refresh]);

  const upload = useCallback(
    async (file, { replaces, key: existingKey } = {}) => {
      const key = existingKey || `${file.name}-${file.size}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      files.current.set(key, file);
      setUploads((u) =>
        existingKey
          ? u.map((x) => (x.key === key ? { ...x, progress: 0, error: '' } : x))
          : [...u, { key, filename: file.name, progress: 0, error: '' }],
      );
      try {
        const res = await docsAPI.upload(file, (e) => {
          const progress = e.total ? Math.round((e.loaded / e.total) * 100) : 0;
          setUploads((u) => u.map((x) => (x.key === key ? { ...x, progress } : x)));
        });
        files.current.delete(key);
        if (res?.data?.id != null) {
          docFiles.current.set(res.data.id, file);
          // Show the server's row at once instead of waiting for the next poll.
          setDocuments((docs) => [res.data, ...docs.filter((d) => d.id !== res.data.id && d.id !== replaces)]);
        }
        setUploads((u) => u.filter((x) => x.key !== key));
        if (replaces) {
          try {
            await docsAPI.remove(replaces);
          } catch {
            /* the backend may already have replaced it */
          }
        }
        await refresh();
        return { ok: true };
      } catch (err) {
        const message = errorMessage(err, 'Something went wrong while uploading your document.');
        setUploads((u) => u.map((x) => (x.key === key ? { ...x, error: message } : x)));
        return { ok: false, message };
      }
    },
    [refresh],
  );

  const dismissUpload = useCallback((key) => {
    files.current.delete(key);
    setUploads((u) => u.filter((x) => x.key !== key));
  }, []);

  /** Retry a browser upload that never reached the server. */
  const retryUpload = useCallback(
    (key) => {
      const file = files.current.get(key);
      if (file) upload(file, { key });
    },
    [upload],
  );

  /** Re-send a failed document's file if we still have it. Returns false if the user must pick it again. */
  const retryDocument = useCallback(
    (id) => {
      const file = docFiles.current.get(id);
      if (!file) return false;
      docFiles.current.delete(id);
      upload(file, { replaces: id });
      return true;
    },
    [upload],
  );

  const remove = useCallback(
    async (id) => {
      await docsAPI.remove(id);
      setDocuments((docs) => docs.filter((d) => d.id !== id));
      refresh();
    },
    [refresh],
  );

  return { documents, loaded, loadError, uploads, upload, dismissUpload, retryUpload, retryDocument, remove, refresh };
}
