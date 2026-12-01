import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import type { AgeProfile, ReportPersona, SpotChecks, UpdateSettingsRequest } from '../client';
import {
  getDeviceStatusOptions, getSettingsOptions, getSettingsQueryKey, updateSettingsMutation,
} from '../client/@tanstack/react-query.gen';
import { Field, ToggleRow, controlClasses } from '../components/forms';
import { PersonaPicker } from '../components/PersonaPicker';
import { SyncChip } from '../components/SyncChip';
import { Button, Card, EmptyState, ErrorNotice, LoadingState, buttonClasses, cx } from '../components/ui';
import { toToast } from '../lib/api';
import { useHousehold } from '../lib/household';
import { notifySuccess } from '../lib/toast';

const SPOT_CHECKS: Array<{ value: SpotChecks; label: string }> = [
  { value: 'off', label: 'Off' }, { value: 'normal', label: 'Normal' }, { value: 'frequent', label: 'Frequent' },
];
const AGE_PROFILES: Array<{ value: AgeProfile; label: string }> = [
  { value: 'lower_secondary', label: 'Lower secondary (M1–M3)' }, { value: 'elementary', label: 'Elementary (P1–P6)' },
];

/** P-03: family rules, with the persona presets on top. */
export function RulesPage() {
  const { device, student } = useHousehold();
  if (!device) return <NoDesk name={student.display_name} />;
  return <Rules thingId={device.thing_id} studentName={student.display_name} />;
}

function NoDesk({ name }: { name: string }) {
  return <div className="grid gap-5">
    <h1 className="type-display-m m-0">Family rules</h1>
    <Card><EmptyState title={`Pair ${name}’s desk to begin`} description="The rules live on the desk, so there is nothing to set until it is paired."
      action={<Link to="/pair" className={buttonClasses({ touch: true })}>Pair a desk</Link>} /></Card>
  </div>;
}

function Rules({ thingId, studentName }: { thingId: string; studentName: string }) {
  const queryClient = useQueryClient();
  const settings = useQuery(getSettingsOptions({ path: { thingId } }));
  const status = useQuery(getDeviceStatusOptions({ path: { thingId } }));
  const update = useMutation(updateSettingsMutation());
  // Edits the guardian has made and not saved yet. A saved response (or a persona preset) replaces them.
  const [edits, setEdits] = useState<UpdateSettingsRequest>({});

  if (settings.isPending) return <LoadingState variant="rules" />;
  if (settings.isError) {
    return <ErrorNotice tone="danger" action={<Button variant="secondary" onClick={() => { void settings.refetch(); }}>Try again</Button>}>
      We couldn’t load the family rules. Check your connection and try again.
    </ErrorNotice>;
  }

  const { rules, custom, sync } = settings.data;
  const shown = {
    ai_images: edits.ai_images ?? rules.ai_images ?? true,
    enforcement_buzzer: edits.enforcement_buzzer ?? rules.enforcement_buzzer,
    spot_checks: edits.spot_checks ?? rules.spot_checks ?? 'normal',
    age_profile: edits.age_profile ?? rules.age_profile,
    cousin_name: edits.cousin_name ?? rules.cousin_name ?? 'your cousin',
    report_persona: rules.report_persona ?? 'supportive',
    off_task: edits.evidence_photos?.off_task ?? rules.evidence_photos?.off_task ?? false,
    posture: edits.evidence_photos?.posture ?? rules.evidence_photos?.posture ?? false,
  };
  const dirty = Object.keys(edits).length > 0;
  const cousinBlank = shown.report_persona === 'asian_parent' && shown.cousin_name.trim() === '';
  const running = status.data?.current?.state === 'ACTIVE' || status.data?.current?.state === 'PAUSED';

  function edit(patch: UpdateSettingsRequest) { setEdits(previous => ({ ...previous, ...patch })); }
  function editEvidence(kind: 'off_task' | 'posture', value: boolean) {
    setEdits(previous => ({ ...previous, evidence_photos: { ...previous.evidence_photos, [kind]: value } }));
  }

  async function send(body: UpdateSettingsRequest) {
    try {
      const view = await update.mutateAsync({ path: { thingId }, body });
      queryClient.setQueryData(getSettingsQueryKey({ path: { thingId } }), view);
      setEdits({});
      notifySuccess(running ? 'Rules saved. They apply from the next assignment.' : 'Rules saved.');
    } catch (error) {
      toToast(error, { label: 'Try again', onAction: () => { void send(body); } });
    }
  }

  // Unsaved edits go along with the persona: the server applies the preset, then those changes on top.
  const choosePersona = (persona: ReportPersona) => {
    if (persona !== shown.report_persona) void send({ ...trimmed(edits), report_persona: persona });
  };

  return <div className="grid gap-5">
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
      <h1 className="type-display-m m-0">Family rules · {studentName}</h1>
      <SyncChip sync={sync} />
    </div>

    <PersonaPicker value={shown.report_persona} custom={custom} disabled={update.isPending} onChoose={choosePersona} />

    <Card className="px-5 py-1">
      <ToggleRow title="Cloud AI desk photos" description="When the desk can’t tell, it sends one desk-area photo (below the shoulders) to cloud AI. Never stored. Off: those checks count as unverified."
        checked={shown.ai_images} onChange={value => edit({ ai_images: value })} />
      <ToggleRow title="Buzzer for confirmed phone use" description="Three beeps when two checks in a row see the phone or head down."
        checked={shown.enforcement_buzzer} onChange={value => edit({ enforcement_buzzer: value })} />
      <ToggleRow title="Photos of off-task moments" description={`A photo from the desk camera when the phone or head-down is confirmed. ${studentName} sees each one.`}
        checked={shown.off_task} onChange={value => editEvidence('off_task', value)} />
      <ToggleRow title="Photos of posture warnings" description="A photo when the desk warns about slouching or leaning."
        checked={shown.posture} onChange={value => editEvidence('posture', value)} />
    </Card>

    <Card className="grid gap-5 p-5">
      <fieldset className="m-0 grid gap-2 border-0 p-0">
        <legend className="mb-2 p-0 text-[13px] font-semibold">Random checks</legend>
        <div className="grid grid-cols-3 gap-1 rounded-lg bg-sage-light p-1">
          {SPOT_CHECKS.map(option => <label key={option.value} className={cx(
            'grid min-h-11 cursor-pointer place-items-center rounded-md text-sm font-semibold has-focus-visible:outline-2 has-focus-visible:outline-pine',
            shown.spot_checks === option.value ? 'bg-surface text-ink shadow-sm' : 'text-muted-strong',
          )}>
            <input type="radio" name="spot_checks" className="sr-only" value={option.value} checked={shown.spot_checks === option.value} onChange={() => edit({ spot_checks: option.value })} />
            {option.label}
          </label>)}
        </div>
        <p className="m-0 text-[13px] leading-5 text-muted-strong">The desk checks at random moments during assignments.</p>
      </fieldset>
      <Field label="Age profile">
        <select className={controlClasses} value={shown.age_profile} onChange={event => edit({ age_profile: event.target.value as AgeProfile })}>
          {AGE_PROFILES.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
          {shown.age_profile === 'solo' && <option value="solo">Studying alone</option>}
        </select>
      </Field>
      {shown.report_persona === 'asian_parent' && <Field label="Your cousin’s name (fictional)" hint="Shows up in reports, always doing a little better. Not a real person." error={cousinBlank ? 'Enter a name, or pick Supportive.' : null}>
        <input className={controlClasses} value={shown.cousin_name} maxLength={30} onChange={event => edit({ cousin_name: event.target.value })} />
      </Field>}
      <p className="m-0 text-xs text-muted-strong">Report style changes the wording only, never the numbers.</p>
    </Card>

    <p className="m-0 text-[13px] leading-5 text-muted-strong">{studentName} sees these rules on the desk at all times.</p>
    {running && <ErrorNotice tone="info">Rules change from the next assignment.</ErrorNotice>}
    <Button touch disabled={!dirty || cousinBlank || update.isPending} onClick={() => { void send(trimmed(edits)); }}>Save rules</Button>
  </div>;
}

/** The cousin name is trimmed before it is sent, and a blank one is left out (the server rejects ""). */
function trimmed(edits: UpdateSettingsRequest): UpdateSettingsRequest {
  if (edits.cousin_name == null) return edits;
  const { cousin_name: name, ...rest } = edits;
  return name.trim() === '' ? rest : { ...rest, cousin_name: name.trim() };
}
