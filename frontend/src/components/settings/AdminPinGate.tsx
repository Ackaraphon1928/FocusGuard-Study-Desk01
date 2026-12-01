import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button, Card, ErrorNotice } from '../console';
import { ApiError } from '../../lib/api';
import { markAdminUnlocked } from '../../lib/assignments';
import { errorMessage } from '../../lib/format';
import { useAdminUnlockMutation } from '../../lib/queries';
import { notifyError } from '../../lib/toast';

const PIN_PATTERN = /^\d{6}$/;
const pinInputClassName =
  'block h-12 w-full max-w-64 rounded-lg border border-line bg-surface px-3.5 font-mono text-lg font-medium tracking-[0.35em] tabular-nums text-ink disabled:cursor-not-allowed disabled:opacity-50 aria-[invalid=true]:border-danger-ink';

export function AdminPinGate({
  locked,
  description,
  submitLabel = 'Unlock',
}: {
  locked: boolean;
  description?: string;
  submitLabel?: string;
}) {
  const navigate = useNavigate();
  const unlock = useAdminUnlockMutation();
  const [pin, setPin] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);

  async function submitUnlock(candidate: string) {
    try {
      await unlock.mutateAsync({ body: { pin: candidate } });
      markAdminUnlocked();
      setPin('');
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 409) {
          navigate('/setup', { replace: true });
          return;
        }
        if (error.status === 401) {
          notifyError('Wrong PIN.');
          return;
        }
        if (error.status === 423) {
          notifyError('Locked during an assignment.');
          return;
        }
        if (error.status === 429) {
          notifyError('Too many tries. Wait 10 minutes.');
          return;
        }
      }
      notifyError(errorMessage(error), {
        label: 'Retry',
        onAction: () => {
          void submitUnlock(candidate);
        },
      });
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!PIN_PATTERN.test(pin)) {
      setValidationError('Enter the 6-digit PIN.');
      return;
    }
    setValidationError(null);
    void submitUnlock(pin);
  }

  return (
    <Card className="grid gap-4 p-5 sm:p-6">
      {locked && (
        <ErrorNotice tone="warning">
          Desk settings are locked while an assignment is running.
        </ErrorNotice>
      )}
      {description && <p className="m-0 text-sm leading-6 text-muted-strong">{description}</p>}
      <form noValidate onSubmit={handleSubmit} className="grid gap-4">
        <div className="grid gap-2">
          <label htmlFor="admin-pin" className="text-sm font-semibold text-ink">
            Desk PIN
          </label>
          <input
            id="admin-pin"
            type="password"
            inputMode="numeric"
            maxLength={6}
            autoComplete="current-password"
            value={pin}
            disabled={unlock.isPending}
            aria-invalid={validationError ? true : undefined}
            aria-describedby={validationError ? 'admin-pin-error admin-pin-help' : 'admin-pin-help'}
            onChange={event => {
              setPin(event.target.value);
              if (validationError) setValidationError(null);
            }}
            className={pinInputClassName}
          />
          <p id="admin-pin-help" className="m-0 text-xs leading-5 text-muted-strong">
            5 wrong tries: wait 10 minutes.
          </p>
          {validationError && (
            <p id="admin-pin-error" role="alert" className="m-0 text-xs font-medium text-danger-ink">
              {validationError}
            </p>
          )}
        </div>
        <div>
          <Button type="submit" touch disabled={unlock.isPending}>
            {submitLabel}
          </Button>
        </div>
      </form>
    </Card>
  );
}
