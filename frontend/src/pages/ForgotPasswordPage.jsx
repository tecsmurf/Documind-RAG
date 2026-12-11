import { useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { authAPI, errorMessage } from '../api/client';
import AuthLayout from '../components/AuthLayout';
import Field from '../components/Field';

/**
 * Step 1 of a password reset. The server gives the same answer whether or not
 * the email has an account, so this page does too.
 */
export default function ForgotPasswordPage() {
  const location = useLocation();
  const [email, setEmail] = useState(location.state?.email || '');
  const [sentTo, setSentTo] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await authAPI.forgotPassword(email.trim());
      setSentTo(email.trim());
    } catch (err) {
      setError(errorMessage(err, 'Could not send the reset link. Please try again.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout
      title={sentTo ? 'Check your email' : 'Forgot your password?'}
      subtitle={sentTo ? 'A reset link is on its way.' : "Enter your account email and we'll send you a reset link."}
      footer={
        <>
          Remembered it? <Link to="/login">Back to sign in</Link>
        </>
      }
    >
      {sentTo ? (
        <div className="auth-form">
          <p className="notice" role="status">
            If an account exists for <strong>{sentTo}</strong>, we've sent a link to reset the password. It works once
            and expires in 30 minutes. Check your spam folder if you don't see it.
          </p>
          <button type="button" className="btn btn-soft btn-block" onClick={() => setSentTo('')}>
            Use a different email
          </button>
        </div>
      ) : (
        <form onSubmit={submit} className="auth-form">
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <Field label="Email" type="email" autoComplete="email" required autoFocus value={email}
            onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" />
          <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
            {busy ? <span className="spinner" aria-hidden="true" /> : null}
            {busy ? 'Sending…' : 'Send reset link'}
          </button>
        </form>
      )}
    </AuthLayout>
  );
}
