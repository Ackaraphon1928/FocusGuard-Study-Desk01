import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { Button, buttonClasses, Card, EmptyState, ErrorNotice, LoadingState } from '../components/console';
import { ApiError } from '../lib/api';
import { errorMessage, formatTime } from '../lib/format';
import { usePairing, useSetPinMutation } from '../lib/queries';
import { notifyError } from '../lib/toast';

const PIN_PATTERN = /^\d{6}$/;

const pinInputClassName =
  'block h-12 w-full max-w-64 rounded-lg border border-line bg-surface px-3.5 font-mono text-lg font-medium tracking-[0.35em] tabular-nums text-ink disabled:cursor-not-allowed disabled:opacity-50 aria-[invalid=true]:border-danger-ink';

export function SetupPage() {
  const pairing = usePairing();
  const setPin = useSetPinMutation();
  const [pin1, setPin1] = useState('');
  const [pin2, setPin2] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);
  const [pinJustSaved, setPinJustSaved] = useState(false);

  async function submitPin(pin: string) {
    try {
      await setPin.mutateAsync({ body: { pin } });
      setPinJustSaved(true);
      setPin1('');
      setPin2('');
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        notifyError('A desk PIN is already set.');
        void pairing.refetch();
        return;
      }
      if (error instanceof ApiError && error.status === 423) {
        notifyError('Locked during an assignment.');
        return;
      }
      notifyError(errorMessage(error), {
        label: 'Retry',
        onAction: () => {
          void submitPin(pin);
        },
      });
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!PIN_PATTERN.test(pin1)) {
      setValidationError('Enter a 6-digit PIN.');
      return;
    }
    if (pin1 !== pin2) {
      setValidationError("PINs don't match");
      return;
    }
    setValidationError(null);
    void submitPin(pin1);
  }

  if (pairing.isLoading && !pairing.disabled && !pairing.data) {
    return <LoadingState variant="card" message="Checking desk setup…" />;
  }

  if (pairing.disabled) {
    return (
      <Card>
        <EmptyState
          title="Setup isn’t available"
          description="ParentSense is turned off on this desk."
          action={
            <Link to="/home" className={buttonClasses({ variant: 'secondary' })}>
              Back to Home
            </Link>
          }
        />
      </Card>
    );
  }

  if (pairing.isError && !pairing.data && !pinJustSaved) {
    return (
      <Card className="grid gap-5 p-6 sm:p-8">
        <h1 className="type-display-l">Desk setup</h1>
        <ErrorNotice
          error={pairing.error}
          action={
            <Button variant="secondary" onClick={() => void pairing.refetch()}>
              Try again
            </Button>
          }
        />
        <div>
          <Link to="/home" className={buttonClasses({ variant: 'secondary', touch: true })}>
            Back to Home
          </Link>
        </div>
      </Card>
    );
  }

  if (pairing.data?.paired) {
    const household = pairing.data.household_name ?? 'your household';
    const studentSuffix = pairing.data.student_name ? ` · ${pairing.data.student_name}` : '';
    return (
      <Card className="grid gap-5 p-6 sm:p-8">
        <h1 className="type-display-l">Desk paired</h1>
        <p className="m-0 text-sm leading-6 text-muted-strong">
          Paired with {household}{studentSuffix}.
        </p>
        <div>
          <Link to="/home" className={buttonClasses({ touch: true })}>
            Continue to Home
          </Link>
        </div>
      </Card>
    );
  }

  if (pairing.data?.pin_set || pinJustSaved) {
    return (
      <Card className="grid gap-5 p-6 sm:p-8">
        <h1 className="type-display-l">Pair with your Portal</h1>
        {pairing.data?.code ? (
          <>
            <div className="grid justify-items-center gap-2 rounded-xl bg-sage-light p-6 text-center">
              <span className="font-mono text-4xl font-bold tracking-widest tabular-nums text-pine-dark">
                {pairing.data.code}
              </span>
              {pairing.data.expires_at && (
                <span className="type-time tabular-nums text-muted-strong">
                  Expires at {formatTime(pairing.data.expires_at)}
                </span>
              )}
            </div>
            <ErrorNotice tone="info">Waiting for the Portal…</ErrorNotice>
          </>
        ) : (
          <ErrorNotice tone="info">Pairing arrives with the cloud update</ErrorNotice>
        )}
        <div>
          <Link to="/home" className={buttonClasses({ touch: true })}>
            Continue to Home
          </Link>
        </div>
      </Card>
    );
  }

  const describedBy = validationError ? 'setup-pin-error' : undefined;

  return (
    <Card className="grid gap-5 p-6 sm:p-8">
      <h1 className="type-display-l">Choose a desk PIN</h1>
      <p className="m-0 text-sm leading-6 text-muted-strong">
        Needed for pairing and maintenance. Keep it from your student.
      </p>
      <form noValidate onSubmit={handleSubmit} className="grid gap-4">
        <div className="grid gap-2">
          <label htmlFor="setup-pin-1" className="text-sm font-semibold text-ink">
            New PIN (6 digits)
          </label>
          <input
            id="setup-pin-1"
            type="password"
            inputMode="numeric"
            maxLength={6}
            autoComplete="new-password"
            value={pin1}
            disabled={setPin.isPending}
            aria-invalid={validationError ? true : undefined}
            aria-describedby={describedBy}
            onChange={event => {
              setPin1(event.target.value);
              if (validationError) setValidationError(null);
            }}
            className={pinInputClassName}
          />
        </div>

        <div className="grid gap-2">
          <label htmlFor="setup-pin-2" className="text-sm font-semibold text-ink">
            Type it again
          </label>
          <input
            id="setup-pin-2"
            type="password"
            inputMode="numeric"
            maxLength={6}
            autoComplete="new-password"
            value={pin2}
            disabled={setPin.isPending}
            aria-invalid={validationError ? true : undefined}
            aria-describedby={describedBy}
            onChange={event => {
              setPin2(event.target.value);
              if (validationError) setValidationError(null);
            }}
            className={pinInputClassName}
          />
        </div>

        {validationError && (
          <p id="setup-pin-error" role="alert" className="m-0 text-xs font-medium text-danger-ink">
            {validationError}
          </p>
        )}

        <div>
          <Button type="submit" touch disabled={setPin.isPending}>
            Save PIN and continue
          </Button>
        </div>
      </form>
    </Card>
  );
}
