import { useState } from 'react';
import { Activity, Check, PersonStanding, MoveHorizontal, Volume2, Thermometer, Coffee, CameraOff, ScanEye, WifiOff, Info, FlaskConical } from 'lucide-react';
import { api } from '../lib/api';
import { errorMessage, formatNumber, humanize } from '../lib/format';
import { useDesk, useDeskMutation } from '../lib/queries';
import type { DeskState, Scenario, Settings } from '../lib/types';
import { Button, ErrorNotice, Modal } from './console';
import { notify, notifyError } from '../lib/toast';

const demoScenarios = [
  { id: 'normal', title: 'In balance', description: 'Upright, quiet & comfortable', icon: Check },
  { id: 'slouch', title: 'A little slouch', description: 'Sustained posture warning', icon: PersonStanding },
  { id: 'lean_forward', title: 'Leaning in', description: 'Sustained forward-lean hint', icon: PersonStanding },
  { id: 'lean_side', title: 'Leaning to one side', description: 'Watch the posture component', icon: MoveHorizontal },
  { id: 'movement', title: 'Chair movement', description: 'Watch the chair IMU respond', icon: Activity },
  { id: 'noisy', title: 'A noisy room', description: 'A louder room lowers the noise score', icon: Volume2 },
  { id: 'hot', title: 'Feeling the heat', description: 'Temperature and humidity scores drop', icon: Thermometer },
  { id: 'away', title: 'Step away', description: 'Occupancy pauses the session', icon: Coffee },
  { id: 'camera_offline', title: 'Camera disconnected', description: 'Other sensors keep working', icon: CameraOff },
  { id: 'occluded', title: 'An uncertain pose', description: 'Low-confidence vision case', icon: ScanEye },
  { id: 'network_offline', title: 'Sensor network offline', description: 'Stale readings become unknown', icon: WifiOff },
] satisfies {id: Scenario; title: string; description: string; icon: typeof Check}[];
const pcCameraScenarios = new Set<Scenario>(['normal', 'noisy', 'hot', 'movement', 'network_offline']);

export function DemoLab({ open, onClose }: {open: boolean; onClose: () => void}) {
  const { data: state } = useDesk();
  const [fast, setFast] = useState(false);
  const scenarioMutation = useDeskMutation<Scenario>(scenario => api<DeskState>('/demo', { method: 'POST', body: JSON.stringify({ scenario }) }));
  const timingMutation = useDeskMutation<Partial<Settings>, Settings>(settings => api<Settings>('/settings', { method: 'PATCH', body: JSON.stringify(settings) }));
  const rules = state?.rules.filter(r => r.active || r.cooldown_remaining_seconds > 0) ?? [];
  const pcCamera = state?.vision_source === 'pc_camera';
  async function choose(scenario: Scenario) {
    if (pcCamera && !pcCameraScenarios.has(scenario)) return;
    try { await scenarioMutation.mutateAsync(scenario); notify({ message: `${demoScenarios.find(item => item.id === scenario)?.title ?? 'Demo'} scenario is running.`, tone: 'info' }); }
    catch (error) { notifyError(errorMessage(error)); }
  }
  async function enableFastRules() {
    try {
      await timingMutation.mutateAsync({ posture_warning_seconds: 3, lean_warning_seconds: 5, noise_warning_seconds: 3, environment_warning_seconds: 5, warning_cooldown_seconds: 10, break_interval_minutes: .5, eye_break_interval_minutes: .33, break_duration_seconds: 20, occupancy_pause_seconds: 3, occupancy_end_minutes: 1 });
      setFast(true); notify({ message: 'Presentation timing enabled. Change thresholds in Settings to restore normal timing.', tone: 'info' });
    } catch (error) { notifyError(errorMessage(error)); }
  }
  return <Modal drawer open={open} onClose={onClose} title="The demo lab" description={pcCamera ? 'Change simulated environment conditions while your PC camera supplies live posture labels.' : 'Change the conditions at your virtual desk and watch FocusGuard respond. No hardware needed.'}>
    <div className="mb-5 inline-flex items-center gap-2 text-xs font-medium text-pine"><FlaskConical className="size-4" />{pcCamera ? 'PC camera pose + simulated desk sensors.' : 'Live simulated sensors. Real rules.'}</div>
    {pcCamera && <p className="mb-4 text-xs leading-6 text-muted-strong">Live camera posture and occupancy are not overridden by scenarios. To simulate slouching, absence, or camera failures, choose Use simulated vision in the pose lab.</p>}
    <ErrorNotice error={scenarioMutation.error || timingMutation.error} />
    <div className="mt-3 grid grid-cols-2 gap-2.5">{demoScenarios.map(({ id, title, description, icon: Icon }) => <button key={id} onClick={() => void choose(id)} disabled={scenarioMutation.isPending || state?.mode !== 'demo' || (pcCamera && !pcCameraScenarios.has(id))} aria-pressed={state?.scenario === id} className={`flex min-h-28 flex-col items-start rounded-xl border p-4 text-left transition-colors disabled:opacity-50 ${state?.scenario === id ? 'border-sage bg-sage-light' : 'border-line hover:bg-sage-light/50'}`}><Icon className="mb-3 size-5 text-sage" /><strong className="text-xs font-semibold text-ink">{title}</strong><span className="mt-1.5 text-xs leading-5 text-muted-strong">{pcCamera && id === 'normal' ? 'Reset the simulated environment' : pcCamera && id === 'network_offline' ? 'Simulated desk sensors become stale' : description}</span></button>)}</div>
    <div className="mt-5 rounded-xl border border-line bg-canvas p-4"><h3 className="text-xs font-semibold">What your desk is noticing</h3>{rules.length ? rules.map(rule => <div key={rule.id} className="mt-3 flex justify-between gap-3 text-xs"><span className="text-muted-strong">{humanize(rule.id)}</span><strong className="font-medium text-warning-ink-strong">{rule.cooldown_remaining_seconds > 0 ? `${Math.ceil(rule.cooldown_remaining_seconds)}s cooldown` : `${formatNumber(rule.elapsed_seconds, 1)}s / ${formatNumber(rule.threshold_seconds)}s`}</strong></div>) : <p className="mt-2 text-xs leading-6 text-muted-strong">FocusGuard waits for a sustained condition. One uncertain frame won’t trigger a warning.</p>}</div>
    <div className="my-6 flex items-center gap-4"><div><h3 className="text-xs font-semibold">Presentation timing</h3><p className="mt-2 text-xs leading-6 text-muted-strong">Shorter delays and a 30-second break interval. These settings persist until changed.</p></div><Button variant="secondary" onClick={() => void enableFastRules()} disabled={timingMutation.isPending} className="shrink-0">{fast ? 'Fast rules enabled' : 'Enable fast rules'}</Button></div>
    <div className="flex gap-3 rounded-xl bg-sage-light p-4 text-xs leading-6 text-muted-strong"><Info className="mt-1 size-4 shrink-0 text-sage" /><p>{pcCamera ? 'Pose, landmark confidence, and FPS come from your PC camera. Chair and environment readings remain simulated.' : 'Demo readings, confidence, and FPS are simulated.'} Physical devices are never controlled in demo mode.</p></div>
  </Modal>;
}
