import { useState, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../components/AuthProvider';
import { Field, controlClasses } from '../components/forms';
import { Button, ErrorNotice, cx } from '../components/ui';
import { AuthError } from '../lib/auth';
import { SESSION_LOST_MESSAGE, safeNext } from '../lib/session';
import { notifyError, notifySuccess } from '../lib/toast';

type Mode = 'sign-in' | 'sign-up' | 'confirm';

export function Wordmark({ className }: { className?: string }) {
  return <span className={cx('font-display text-2xl leading-none font-bold tracking-tight text-ink', className)}>Parent<span className="text-pine">Sense</span></span>;
}

/** P-00: sign in, create an account and confirm the emailed code. */
export function SignInPage() {
  const auth = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get('next'));
  const expired = params.get('expired') === '1';
  const [mode, setMode] = useState<Mode>('sign-in');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    try { await action(); }
    catch (error) {
      if (error instanceof AuthError && error.code === 'UserNotConfirmedException') setMode('confirm');
      notifyError(error instanceof AuthError ? error.message : "That didn't work. Try again in a moment.");
    } finally { setBusy(false); }
  }

  function resend() {
    void run(async () => { await auth.resendConfirmationCode(email.trim()); notifySuccess('We sent a new code.'); });
  }

  const signInAndGo = async () => { await auth.signIn(email.trim(), password); void navigate(next, { replace: true }); };

  function submit(event: FormEvent) {
    event.preventDefault();
    if (mode === 'sign-in') void run(signInAndGo);
    else if (mode === 'sign-up') void run(async () => { await auth.signUp(email.trim(), password); setMode('confirm'); });
    else void run(async () => { await auth.confirm(email.trim(), code.trim()); await signInAndGo(); });
  }

  const title = mode === 'sign-in' ? 'Sign in' : mode === 'sign-up' ? 'Create your account' : 'Confirm your email';
  const submitLabel = mode === 'sign-in' ? 'Sign in' : mode === 'sign-up' ? 'Create account' : 'Confirm';

  return <main className="mx-auto grid min-h-dvh w-full max-w-md content-start gap-5 px-5 py-10 sm:content-center">
    <Wordmark />
    <h1 className="type-display-m m-0">{title}</h1>
    {mode === 'sign-up' && <p className="-mt-2 mb-0 text-sm leading-6 text-muted-strong">See how assigned study time went, without a camera feed.</p>}
    {expired && mode === 'sign-in' && <ErrorNotice tone="info">{SESSION_LOST_MESSAGE}</ErrorNotice>}
    <form onSubmit={submit} className="grid gap-4" noValidate>
      {mode === 'confirm'
        ? <>
            <p className="m-0 text-sm leading-6 text-muted-strong">We sent a code to {email || 'your email'}. Enter it to confirm it’s you.</p>
            <Field label="Code from your email"><input className={controlClasses} inputMode="numeric" autoComplete="one-time-code" value={code} onChange={event => setCode(event.target.value)} /></Field>
          </>
        : <>
            <Field label="Email"><input className={controlClasses} type="email" autoComplete="email" value={email} onChange={event => setEmail(event.target.value)} /></Field>
            <Field label="Password" hint={mode === 'sign-up' ? 'At least 8 characters with upper and lower case letters, a number and a symbol.' : undefined}>
              <input className={controlClasses} type="password" autoComplete={mode === 'sign-up' ? 'new-password' : 'current-password'} value={password} onChange={event => setPassword(event.target.value)} />
            </Field>
          </>}
      <Button type="submit" touch disabled={busy || (mode === 'confirm' ? !code.trim() : !email.trim() || !password)}>{submitLabel}</Button>
      {mode === 'confirm' && <>
        <Button variant="ghost" disabled={busy || !email.trim()} onClick={resend}>Send a new code</Button>
        <Button variant="ghost" disabled={busy} onClick={() => setMode('sign-in')}>Back to sign in</Button>
      </>}
      {mode === 'sign-up' && <p className="m-0 text-[13px] text-muted-strong">We’ll email a code to confirm it’s you.</p>}
    </form>
    {mode !== 'confirm' && <p className="m-0 text-sm text-ink">
      {mode === 'sign-in' ? 'New here? ' : 'Already have an account? '}
      <button type="button" className="inline-grid min-h-11 place-items-center rounded-lg px-1 font-semibold text-pine underline" onClick={() => setMode(mode === 'sign-in' ? 'sign-up' : 'sign-in')}>
        {mode === 'sign-in' ? 'Create an account' : 'Sign in'}
      </button>
    </p>}
  </main>;
}
