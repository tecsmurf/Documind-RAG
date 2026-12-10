const SAFE_URL = /^(https?:|mailto:)/i;

/** Only http(s) and mailto links survive; javascript:, data:, vbscript:, relative tricks become ''. */
export function safeUrl(url) {
  if (typeof url !== 'string') return '';
  const trimmed = url.trim();
  return SAFE_URL.test(trimmed) ? trimmed : '';
}

/** "Biology_Notes.pdf, p. 12" / "Chapter3.docx, section 'Photosynthesis'". The server builds it from stored metadata. */
export function citationLabel(c) {
  if (c.label) return c.label;
  return `${c.filename || 'Document'}${c.page_number ? `, p. ${c.page_number}` : ''}`;
}

export const NOT_FOUND_ANSWER = "I couldn't find this in your uploaded materials.";

/** True when the answer is the grounded "not found" reply. */
export function isNotFound(text) {
  return typeof text === 'string' && text.replace(/\u2019/g, "'").trim().startsWith(NOT_FOUND_ANSWER);
}

/**
 * The saved answer ends with "Source: ..." lines (for copy/paste and API users).
 * In the UI the same sources are shown as clickable chips, so the lines are hidden there.
 */
export function stripSourceLines(text, citations) {
  if (typeof text !== 'string' || !citations?.length) return text;
  return text.replace(/(\n\s*Source: [^\n]*)+\s*$/, '').trimEnd();
}
