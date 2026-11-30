import { useState } from 'react';
import { FlaskConical } from 'lucide-react';
import { api } from '../../lib/api';
import { errorMessage, formatNumber, humanize } from '../../lib/format';
import { useDeskMutation, useMetrics, useQueryErrorToast } from '../../lib/queries';
import { notifyError } from '../../lib/toast';
import type { DataMode, DeskState, VisionSource } from '../../lib/types';
import { Button, LoadingState, Modal } from '../console';
import { DemoLab } from '../DemoLab';
import { PcCameraPanel } from '../PcCameraPanel';
import { FormSection } from './fields';
import { SegmentedControl } from './SegmentedControl';

const modeOptions: ReadonlyArray<{ value: DataMode; label: string }> = [
  { value: 'demo', label: 'Simulated data' },
  { value: 'hardware', label: 'Desk hardware' },
];
const visionOptions: ReadonlyArray<{ value: Extract<VisionSource, 'simulated' | 'pc_camera'>; label: string }> = [
  { value: 'simulated', label: 'Simulated' },
  { value: 'pc_camera', label: 'PC camera' },
];

function Diagnostic({ label, value, note }: { label: string; value: string; note?: string }) {
  return <div className="min-w-0"><dt className="text-sm text-muted-strong">{label}</dt><dd className="mt-1 text-lg font-semibold tabular-nums">{value}</dd>{note && <dd className="mt-1 text-xs leading-5 text-muted-strong">{note}</dd>}</div>;
}

/**
 * Development builds only (AdminPage lazy-loads this behind import.meta.env.DEV): the data source switch,
 * the demo scenario lab, the vision source switch, the PC camera lab and the telemetry diagnostics.
 */
export function DeveloperSection({ state }: { state: DeskState }) {
  const [confirmMode, setConfirmMode] = useState<DataMode | null>(null);
  const [labOpen, setLabOpen] = useState(false);
  const [pcLabOpen, setPcLabOpen] = useState(false);
  const metrics = useMetrics();
  useQueryErrorToast(metrics, 'Couldn’t load the diagnostics.');
  const switchMode = useDeskMutation<DataMode>(mode => api<DeskState>('/mode', { method: 'POST', body: JSON.stringify({ mode }) }));
  const switchVision = useDeskMutation<'simulated' | 'pc_camera'>(source => api<DeskState>('/demo/vision-source', { method: 'POST', body: JSON.stringify({ source }) }));
  const demo = state.mode === 'demo';
  const data = metrics.data?.mode === state.mode ? metrics.data : undefined;
  const warnings = Object.entries(data?.warning_counts ?? {});

  async function changeMode(mode: DataMode) {
    setConfirmMode(null);
    try { await switchMode.mutateAsync(mode); }
    catch (error) { notifyError(errorMessage(error), { label: 'Try again', onAction: () => { void changeMode(mode); } }); }
  }
  async function changeVision(source: 'simulated' | 'pc_camera') {
    try { await switchVision.mutateAsync(source); }
    catch (error) { notifyError(errorMessage(error), { label: 'Try again', onAction: () => { void changeVision(source); } }); }
  }

  return <FormSection id="developer" title="Developer" description="Only in development builds.">
    <div className="space-y-8">
      <div>
        <h3 className="text-base font-semibold">Data source</h3>
        <p className="mt-1 max-w-prose text-sm text-muted-strong">Simulated data runs the desk without hardware. Switching ends the current session.</p>
        <SegmentedControl className="mt-3" label="Data source" value={state.mode} options={modeOptions} disabled={switchMode.isPending} onChange={mode => { if (mode !== state.mode) setConfirmMode(mode); }} />
      </div>

      <div className="border-t border-line pt-6">
        <h3 className="text-base font-semibold">Simulated vision</h3>
        <p className="mt-1 max-w-prose text-sm text-muted-strong">{demo ? 'Choose where posture comes from while the data is simulated.' : 'Available only while the data is simulated.'}</p>
        <SegmentedControl className="mt-3" label="Vision source" value={state.vision_source === 'pc_camera' ? 'pc_camera' : 'simulated'} options={visionOptions} disabled={!demo || switchVision.isPending} onChange={source => void changeVision(source)} />
      </div>

      <div className="border-t border-line pt-6">
        <h3 className="text-base font-semibold">Scenarios</h3>
        <p className="mt-1 max-w-prose text-sm text-muted-strong">Change the simulated room and posture to see how the desk reacts.</p>
        <Button className="mt-3" variant="secondary" touch onClick={() => setLabOpen(true)}><FlaskConical aria-hidden />Open the scenario lab</Button>
        <DemoLab open={labOpen} onClose={() => setLabOpen(false)} />
      </div>

      <div className="border-t border-line pt-6">
        <h3 className="text-base font-semibold">PC camera lab</h3>
        <p className="mt-1 max-w-prose text-sm text-muted-strong">Try posture tracking with this computer’s webcam.</p>
        {pcLabOpen
          ? <div className="mt-4"><PcCameraPanel state={state} /><Button className="mt-3" variant="ghost" onClick={() => setPcLabOpen(false)}>Hide the PC camera lab</Button></div>
          : <Button className="mt-3" variant="secondary" touch onClick={() => setPcLabOpen(true)}>Show the PC camera lab</Button>}
      </div>

      <div className="border-t border-line pt-6">
        <h3 className="text-base font-semibold">Diagnostics</h3>
        {metrics.isPending ? <LoadingState message="Loading diagnostics…" /> : <dl className="mt-4 grid gap-x-8 gap-y-5 sm:grid-cols-2">
          <Diagnostic label="Accepted readings" value={formatNumber(data?.telemetry_messages)} />
          <Diagnostic label="Rejected readings" value={formatNumber(data?.invalid_messages)} />
          <Diagnostic label="Camera frames per second" value={data?.observed_fps == null ? 'No reading' : formatNumber(data.observed_fps, 1)} note={demo && state.vision_source !== 'pc_camera' ? 'Simulated; run the PC camera or the Pi camera to measure it.' : undefined} />
          <Diagnostic label="Ingestion latency" value={data?.ingestion_latency_ms.mean == null ? 'No reading' : `${formatNumber(data.ingestion_latency_ms.mean, 1)} ms`} note={data ? `p95 ${formatNumber(data.ingestion_latency_ms.p95, 1)} ms · ${data.ingestion_latency_ms.samples} samples` : undefined} />
          <Diagnostic label="Reminders and warnings" value={warnings.length ? warnings.map(([name, count]) => `${humanize(name)} ${count}`).join(' · ') : 'None yet'} />
        </dl>}
      </div>
    </div>

    <Modal open={confirmMode !== null} onClose={() => setConfirmMode(null)} title="Switch the data source?" description="This ends the current session and clears the readings.">
      <div className="flex flex-wrap justify-end gap-3">
        <Button variant="secondary" touch onClick={() => setConfirmMode(null)}>Keep current source</Button>
        <Button variant="danger" touch onClick={() => { if (confirmMode) void changeMode(confirmMode); }}>End session and switch</Button>
      </div>
    </Modal>
  </FormSection>;
}
