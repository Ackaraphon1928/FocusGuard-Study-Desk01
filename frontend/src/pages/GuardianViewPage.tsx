import { Link } from 'react-router-dom';
import { ArrowLeft, ShieldCheck, Unlock } from 'lucide-react';
import type { AssignmentView, FamilyRules } from '../client';
import { LedgerBar, LockBanner, StateChip } from '../components/assignments';
import { EvidencePhotoList } from '../components/assignments/EvidenceNotice';
import { Badge, buttonClasses, Card, EmptyState, ErrorNotice, LoadingState } from '../components/console';
import { isLockingState } from '../lib/assignments';
import { useEvidencePhotos, useFamilyRules, useGuardianView, useQueryErrorToast } from '../lib/queries';

interface RuleItem {
  text: string;
  note?: string;
}

function spotChecksDescription(spotChecks: FamilyRules['spot_checks']): string {
  if (spotChecks === 'frequent') return 'Random checks, about every 45 seconds on average';
  if (spotChecks === 'normal') return 'Random checks, about every 90 seconds on average';
  return 'Random checks: off';
}

function buildRuleItems(rules: FamilyRules, solo: boolean): RuleItem[] {
  const items: RuleItem[] = [
    { text: spotChecksDescription(rules.spot_checks) },
    rules.ai_images
      ? {
          text: 'Desk-area photo to cloud AI when the desk can’t tell: on',
          note: 'Below the shoulders only, never stored.',
        }
      : { text: 'Desk-area photo to cloud AI when the desk can’t tell: off' },
    {
      text: rules.enforcement_buzzer
        ? 'Buzzer when off-task is confirmed twice: on'
        : 'Buzzer when off-task is confirmed twice: off',
    },
    {
      text: rules.evidence_photos?.off_task
        ? 'Photos of off-task moments: on'
        : 'Photos of off-task moments: off',
    },
    {
      text: rules.evidence_photos?.posture
        ? 'Photos of posture warnings: on'
        : 'Photos of posture warnings: off',
    },
  ];

  if (!solo) {
    items.push(
      rules.report_persona === 'asian_parent'
        ? {
            text: 'Report style: Asian Parent Mode',
            note: 'Only changes guardian reports; this Console stays calm.',
          }
        : { text: 'Report style: Supportive' },
    );
  }

  return items;
}

function LockStatusSection({
  locked,
  sharingPaused,
  active,
}: {
  locked: boolean;
  sharingPaused: boolean;
  active: AssignmentView | null;
}) {
  if (locked) {
    return (
      <LockBanner
        paused={sharingPaused}
        detail={!sharingPaused && active?.state === 'HANDIN_PENDING' ? 'hand-in in progress · settings locked' : undefined}
      />
    );
  }

  return (
    <Card className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
      <div className="flex items-center gap-2.5 text-sm font-medium text-ink">
        <Unlock aria-hidden className="size-4 shrink-0 text-pine" />
        <span>Desk settings are unlocked.</span>
      </div>
      <Badge tone="good">Unlocked</Badge>
    </Card>
  );
}

function CurrentAssignmentCard({
  active,
  sharingPaused,
}: {
  active: AssignmentView;
  sharingPaused: boolean;
}) {
  return (
    <Card className="grid gap-4 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="type-display-m">{active.title}</h2>
          <StateChip state={active.state} />
        </div>
        <Link
          to={`/assignments/${active.assignment_id}`}
          className={buttonClasses({ variant: 'secondary', touch: true })}
        >
          Open assignment
        </Link>
      </div>
      <LedgerBar totals={active.ledger} size="lg" />
      {sharingPaused && (
        <ErrorNotice tone="warning">Sharing is paused. Your guardian sees that you paused.</ErrorNotice>
      )}
    </Card>
  );
}

function SharedNowCard({ shares }: { shares: readonly string[] }) {
  return (
    <Card className="grid gap-3 p-6">
      <h2 className="text-base font-semibold">Shared right now</h2>
      {shares.length > 0 ? (
        <ul className="m-0 grid list-none gap-2.5 p-0 text-sm leading-6 text-ink">
          {shares.map((line, index) => (
            <li key={`${index}-${line}`} className="flex items-start gap-2.5">
              <ShieldCheck aria-hidden className="mt-1 size-4 shrink-0 text-pine" />
              <span>{line}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="m-0 text-sm leading-6 text-muted-strong">
          Only desk online status is shared right now.
        </p>
      )}
    </Card>
  );
}

function FamilyRulesCard({ rules, solo }: { rules: FamilyRules; solo: boolean }) {
  const items = buildRuleItems(rules, solo);

  return (
    <Card className="grid gap-3 p-6">
      <h2 className="text-base font-semibold">{solo ? 'My rules' : 'Family rules'}</h2>
      <ul className="m-0 grid list-none divide-y divide-line p-0">
        {items.map((item) => (
          <li key={item.text} className="grid gap-1 py-2.5 first:pt-0 last:pb-0">
            <span className="text-sm leading-6 tabular-nums text-ink">{item.text}</span>
            {item.note && <span className="text-xs leading-5 text-muted-strong">{item.note}</span>}
          </li>
        ))}
      </ul>
      <p className="m-0 text-xs leading-5 text-muted-strong">
        {solo ? 'Managed in your Portal.' : 'Set by your guardian. Read-only on this desk.'}
      </p>
    </Card>
  );
}

function EvidencePhotosCard({ rules, assignmentId }: { rules: FamilyRules; assignmentId: string | undefined }) {
  const evidenceOn = Boolean(rules.evidence_photos?.off_task || rules.evidence_photos?.posture);
  const evidence = useEvidencePhotos(Boolean(assignmentId));
  const photos = evidence.data?.filter(photo => photo.assignment_id === assignmentId) ?? [];

  return (
    <Card className="p-6">
      <section aria-labelledby="evidence-photos" className="grid gap-2">
        <h2 id="evidence-photos" className="text-base font-semibold">Evidence photos</h2>
        {photos.length > 0 ? <EvidencePhotoList photos={photos} /> : <p className="m-0 text-sm leading-6 text-muted-strong">
          {evidenceOn
            ? 'No photos have been saved for this assignment.'
            : 'Evidence photos are turned off. No photos are saved during assignments.'}
        </p>}
      </section>
    </Card>
  );
}

function OutsideAssignmentsCard() {
  return (
    <Card className="grid gap-2 p-6">
      <h2 className="text-base font-semibold">Outside assignments</h2>
      <p className="m-0 text-sm leading-6 text-muted-strong">
        Outside assignments, your guardian only sees that the desk is online unless you choose to share more in{' '}
        <Link to="/settings" className="font-semibold text-pine no-underline hover:underline">
          Settings
        </Link>
        .
      </p>
    </Card>
  );
}

export function GuardianViewPage() {
  const guardianView = useGuardianView();
  const familyRules = useFamilyRules();

  const guardianSettled = guardianView.data !== undefined || guardianView.disabled;
  const rulesSettled = familyRules.data !== undefined || familyRules.disabled;
  const loading = (guardianView.isLoading || familyRules.isLoading) && !guardianSettled && !rulesSettled;
  const queryError = guardianView.error ?? familyRules.error;
  const hasLoadedData = guardianView.data !== undefined || familyRules.data !== undefined;

  useQueryErrorToast(
    {
      isError: !loading && hasLoadedData && Boolean(queryError),
      error: queryError,
      refetch: () => {
        void guardianView.refetch();
        return familyRules.refetch();
      },
    },
    'Couldn’t refresh the guardian view.',
  );

  if (loading) {
    return <LoadingState variant="guardian" message="Loading guardian view…" />;
  }

  const rules = guardianView.data?.rules ?? familyRules.data?.rules ?? null;
  const active = guardianView.data?.active ?? null;
  const shares = guardianView.data?.shares ?? [];
  const sharingPaused = guardianView.data?.sharing_paused ?? false;
  const locked = familyRules.data?.locked ?? Boolean(active && isLockingState(active.state));
  const disabled = guardianView.disabled && familyRules.disabled;
  const solo = rules?.age_profile === 'solo';
  const unpaired = disabled || rules === null;

  return (
    <div className="grid gap-5">
      <div>
        <Link
          to={active ? `/assignments/${active.assignment_id}` : '/home'}
          className="inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-pine no-underline hover:underline"
        >
          <ArrowLeft aria-hidden className="size-4" />
          {active ? 'Back to the assignment' : 'Home'}
        </Link>
      </div>

      <div className="grid gap-2">
        <h1 className="type-display-l">
          {solo ? 'What’s saved to my account' : 'What my guardian sees'}
        </h1>
        <p className="m-0 text-sm leading-6 text-muted-strong">
          This is the same view the Portal shows, made by the same filter. No live camera feed is ever sent.
        </p>
      </div>

      {!hasLoadedData && queryError && <ErrorNotice error={queryError} />}

      {unpaired ? (
        <>
          <Card>
            <EmptyState
              title="Not paired with a guardian. Nothing is shared."
              description="Once this desk is paired with a guardian, the active rules and sharing summary will appear here."
              action={
                <Link to="/home" className={buttonClasses({ variant: 'secondary', touch: true })}>
                  Back to Home
                </Link>
              }
            />
          </Card>
          {active && (
            <>
              <CurrentAssignmentCard active={active} sharingPaused={sharingPaused} />
              <LockStatusSection locked={locked} sharingPaused={sharingPaused} active={active} />
            </>
          )}
        </>
      ) : (
        <>
          <LockStatusSection locked={locked} sharingPaused={sharingPaused} active={active} />
          {active && <CurrentAssignmentCard active={active} sharingPaused={sharingPaused} />}
          <SharedNowCard shares={shares} />
          <FamilyRulesCard rules={rules} solo={solo} />
          <EvidencePhotosCard rules={rules} assignmentId={active?.assignment_id} />
          <OutsideAssignmentsCard />
        </>
      )}
    </div>
  );
}
