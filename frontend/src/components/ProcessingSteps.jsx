/**
 * Real pipeline progress: one bar and one sentence instead of six tiny dots.
 * "Uploading" comes from the browser's upload progress; every later value
 * comes from the server (`processing_stage` + `processing_progress`, which
 * advances per embedded batch for large PDFs).
 */
import { STEPS, overallProgress, stepIndex } from '../lib/steps';

export default function ProcessingSteps({ stage, progress, uploadProgress }) {
  const step = STEPS[stepIndex(stage)];
  const value = overallProgress(stage, progress, uploadProgress);
  let detail = step.detail;
  if (stage === 'uploading') {
    // From the browser: bytes in flight. From the server: received, waiting for a free worker.
    if (uploadProgress == null) detail = 'Queued, starting soon';
    else if (uploadProgress >= 100) detail = 'Upload complete, starting';
  }
  return (
    <div className="progress" aria-live="polite">
      <div className="progress-row">
        <span className="progress-label">
          <span className="progress-spinner" aria-hidden="true" />
          {detail}…
        </span>
        <span className="progress-value">{value}%</span>
      </div>
      <div
        className="progress-track"
        role="progressbar"
        aria-label={`${step.label}: ${detail}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value}
      >
        <span className="progress-fill" style={{ transform: `scaleX(${Math.max(0.02, value / 100)})` }} />
      </div>
      <ol className="progress-steps" aria-hidden="true">
        {STEPS.slice(0, -1).map((s, i) => (
          <li key={s.key} className={i < stepIndex(stage) ? 'done' : i === stepIndex(stage) ? 'active' : ''}>
            {s.label}
          </li>
        ))}
      </ol>
    </div>
  );
}
