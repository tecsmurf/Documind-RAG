import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';

vi.mock('../api/client', async (orig) => {
  const actual = await orig();
  return { ...actual, authAPI: { ...actual.authAPI, forgotPassword: vi.fn(), resetPassword: vi.fn() } };
});

import { authAPI } from '../api/client';
import { AuthContext } from '../hooks/authContext';
import ForgotPasswordPage from '../pages/ForgotPasswordPage';
import LoginPage from '../pages/LoginPage';
import ResetPasswordPage from '../pages/ResetPasswordPage';

window.matchMedia = window.matchMedia || (() => ({ matches: false, addEventListener() {}, removeEventListener() {} }));

function LoginState() {
  const location = useLocation();
  return <p>login page {location.state?.passwordReset ? 'reset-done' : ''}</p>;
}

function renderAt(element, path, auth = {}) {
  return render(
    <AuthContext.Provider value={{ login: vi.fn(), endSession: vi.fn(), ...auth }}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/login" element={element.login || <LoginState />} />
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
          <Route path="/reset-password" element={<ResetPasswordPage />} />
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  );
}

describe('forgot password', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.history.replaceState(null, '', '/');
  });

  it('login page links to forgot password and carries the typed email', async () => {
    renderAt({ login: <LoginPage /> }, '/login');
    await userEvent.type(screen.getByLabelText('Email'), 'a@b.co');
    await userEvent.click(screen.getByRole('link', { name: 'Forgot password?' }));
    expect(screen.getByRole('heading', { name: 'Forgot your password?' })).toBeInTheDocument();
    expect(screen.getByLabelText('Email')).toHaveValue('a@b.co');
  });

  it('shows the same neutral confirmation after sending', async () => {
    authAPI.forgotPassword.mockResolvedValue({ data: {} });
    renderAt({}, '/forgot-password');
    await userEvent.type(screen.getByLabelText('Email'), 'who@example.com');
    await userEvent.click(screen.getByRole('button', { name: 'Send reset link' }));
    expect(await screen.findByRole('heading', { name: 'Check your email' })).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('If an account exists for who@example.com');
    expect(authAPI.forgotPassword).toHaveBeenCalledWith('who@example.com');
  });

  it('shows rate limit errors', async () => {
    authAPI.forgotPassword.mockRejectedValue({ response: { status: 429, data: { detail: 'Too many requests. Please wait 60 seconds and try again.' } } });
    renderAt({}, '/forgot-password');
    await userEvent.type(screen.getByLabelText('Email'), 'who@example.com');
    await userEvent.click(screen.getByRole('button', { name: 'Send reset link' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Too many requests');
  });
});

describe('reset password', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('without a token shows the expired-link screen', () => {
    window.history.replaceState(null, '', '/reset-password');
    renderAt({}, '/reset-password');
    expect(screen.getByRole('heading', { name: 'Link expired' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Request a new link' })).toBeInTheDocument();
  });

  it('reads the token from the fragment, strips it, resets and signs out locally', async () => {
    window.history.replaceState(null, '', '/reset-password#token=abc123');
    authAPI.resetPassword.mockResolvedValue({ data: {} });
    const endSession = vi.fn();
    renderAt({}, '/reset-password', { endSession });
    expect(window.location.hash).toBe('');
    await userEvent.type(screen.getByLabelText('New password'), 'new password 1');
    await userEvent.type(screen.getByLabelText('Confirm new password'), 'new password 1');
    await userEvent.click(screen.getByRole('button', { name: 'Set new password' }));
    expect(await screen.findByText(/login page reset-done/)).toBeInTheDocument();
    expect(authAPI.resetPassword).toHaveBeenCalledWith({ token: 'abc123', password: 'new password 1' });
    expect(endSession).toHaveBeenCalled();
  });

  it('catches mismatched passwords before calling the API', async () => {
    window.history.replaceState(null, '', '/reset-password#token=abc123');
    renderAt({}, '/reset-password');
    await userEvent.type(screen.getByLabelText('New password'), 'new password 1');
    await userEvent.type(screen.getByLabelText('Confirm new password'), 'new password 2');
    await userEvent.click(screen.getByRole('button', { name: 'Set new password' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('do not match');
    expect(authAPI.resetPassword).not.toHaveBeenCalled();
  });

  it('a rejected token switches to the expired-link screen', async () => {
    window.history.replaceState(null, '', '/reset-password#token=used');
    authAPI.resetPassword.mockRejectedValue({ response: { status: 400, data: { detail: 'invalid' } } });
    renderAt({}, '/reset-password');
    await userEvent.type(screen.getByLabelText('New password'), 'new password 1');
    await userEvent.type(screen.getByLabelText('Confirm new password'), 'new password 1');
    await userEvent.click(screen.getByRole('button', { name: 'Set new password' }));
    expect(await screen.findByRole('heading', { name: 'Link expired' })).toBeInTheDocument();
  });
});
