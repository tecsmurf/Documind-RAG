import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { authAPI, errorMessage } from '../api/client';
import AuthLayout from '../components/AuthLayout';
import Field from '../components/Field';
import { useAuth } from '../hooks/authContext';

/** Reads the token from the link's #token=… fragment (never sent to any server) and removes it from the address bar. */
function takeTokenFromUrl() {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''));
  const token = params.get('token') || '';
  if (token) window.history.replaceState(window.history.state, '', window.location.pathname);
  return token;
}

export default function ResetPasswordPage() {
  const navigate = useNavigate();
  const { endSession } = useAuth();
  const [token] = useState(takeTokenFromUrl);
  const [form, setForm] = useState({ password: '', confirm: '' });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [linkInvalid, setLinkInvalid] = useState(!token);

  const submit = async (e) => {
    e.preventDefault();
    setError('');
    if (form.password !== form.confirm) {
      setError('The two passwords do not match.');
      return;
    }
    setBusy(true);
    try {
      await authAPI.resetPassword({ token, password: form.password });
      endSession?.(); // the reset signed out every session, including this browser's
      navigate('/login', { replace: true, state: { passwordReset: true } });
    } catch (err) {
      if (err.response?.status === 400) setLinkInvalid(true);
      else setError(errorMessage(err, 'Could not change the password. Please try again.'));
    } finally {
      setBusy(false);
    }
  };

  if (linkInvalid) {
    return (
      <AuthLayout
        title="Link expired"
        subtitle="This reset link is invalid, already used or expired."
        footer={<Link to="/login">Back to sign in</Link>}
      >
        <div className="auth-form">
          <p className="form-error" role="alert">
            Reset links work once and expire after 30 minutes. Request a new one to continue.
          </p>
          <Link to="/forgot-password" className="btn btn-primary btn-block">
            Request a new link
          </Link>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Choose a new password"
      subtitle="You'll be signed out everywhere and can sign in with the new password."
      footer={<Link to="/login">Back to sign in</Link>}
    >
      <form onSubmit={submit} className="auth-form">
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <Field label="New password" type="password" autoComplete="new-password" required minLength={8} maxLength={72}
          autoFocus value={form.password} hint="At least 8 characters."
          onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="New password" />
        <Field label="Confirm new password" type="password" autoComplete="new-password" required minLength={8}
          maxLength={72} value={form.confirm}
          onChange={(e) => setForm({ ...form, confirm: e.target.value })} placeholder="Repeat new password" />
        <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
          {busy ? <span className="spinner" aria-hidden="true" /> : null}
          {busy ? 'Saving…' : 'Set new password'}
        </button>
      </form>
    </AuthLayout>
  );
}
