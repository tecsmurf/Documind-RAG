/**
 * Branding resolved from build-time env vars. Plain JS with no import.meta, so vite.config.js
 * (index.html title/description) and the app share the same defaults.
 *
 *   VITE_APP_NAME         default "DocuMind"
 *   VITE_APP_TAGLINE      default "AI Document Intelligence" (or "AI study buddy" in study mode)
 *   VITE_APP_DESCRIPTION  default general-purpose description (or study wording in study mode)
 *   VITE_APP_MODE         "study" turns on study-specific copy; anything else is general
 */
export function resolveBrand(env = {}) {
  const clean = (v) => (typeof v === 'string' ? v.trim() : '');
  const mode = clean(env.VITE_APP_MODE).toLowerCase() === 'study' ? 'study' : 'general';
  const study = mode === 'study';
  const name = clean(env.VITE_APP_NAME) || 'DocuMind';
  return {
    mode,
    name,
    tagline: clean(env.VITE_APP_TAGLINE) || (study ? 'AI study buddy' : 'AI Document Intelligence'),
    description:
      clean(env.VITE_APP_DESCRIPTION) ||
      (study
        ? `${name}: an AI study buddy that answers questions from your own PDF and Word notes, with page and section citations.`
        : `${name}: ask questions about your documents and get answers with citations.`),
  };
}

/** Split a name for the two-tone logo: "DocuMind" -> ["Docu", "Mind"], "neurodocs" -> ["neuro", "docs"]. */
export function splitName(name) {
  const camel = name.slice(1).search(/[A-Z]/);
  if (camel >= 0) return [name.slice(0, camel + 1), name.slice(camel + 1)];
  const m = name.match(/^(.+?)(docs|mind)$/i);
  return m ? [m[1], m[2]] : [name, ''];
}
