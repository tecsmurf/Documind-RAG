import { APP_NAME, splitName } from '../lib/brand';

/** App mark: two stacked pages with a spark, drawn in CSS 3D. The name comes from VITE_APP_NAME. */
export default function Logo({ size = 'md', withText = true }) {
  const [head, tail] = splitName(APP_NAME);
  return (
    <span className={`logo logo-${size}`}>
      <span className="logo-mark" aria-hidden="true">
        <span className="logo-page back" />
        <span className="logo-page front" />
        <span className="logo-spark" />
      </span>
      {withText && (
        <span className="logo-text">
          {head}
          {tail && <span>{tail}</span>}
        </span>
      )}
    </span>
  );
}
