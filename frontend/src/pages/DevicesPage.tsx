import { ArrowRight, Camera, Cpu, Database, Mic, Move, Radio, ShieldCheck, Sparkles, Thermometer, Volume2, Wifi } from 'lucide-react';
import type { DataMode, DeskState } from '../lib/types';
import { api } from '../lib/api';
import { useDesk, useDeskMutation } from '../lib/queries';
import { formatNumber, formatTime, humanize, postureLabel } from '../lib/format';
import { rotationRate } from '../lib/studyConditions';
import { Badge, Card, ErrorNotice } from '../components/ui';
import { useToast } from '../lib/toast';

function healthLabel(value: unknown): string {
  if (value === true) return 'Connected';
  if (value === false) return 'Offline';
  if (value && typeof value === 'object' && 'status' in value) return humanize(String(value.status));
  return typeof value === 'string' && value ? humanize(value) : 'Not configured';
}

interface DeviceDefinition { id: string; title: string; subtitle: string; Icon: typeof Radio; topic?: string; transport: string; primary: string; secondary: string; extra?: [string, string][] }

export function DevicesPage() {
  const desk = useDesk();
  const { notify } = useToast();
  const modeMutation = useDeskMutation<DataMode>((mode) => api<DeskState>('/mode', { method: 'POST', body: JSON.stringify({ mode }) }));
  if (!desk.data) return <ErrorNotice error={desk.error} />;
  const state = desk.data;
  const { sensors, health, mode } = state;
  const pcCamera = mode === 'demo' && state.vision_source === 'pc_camera';
  const rotation = rotationRate(sensors);
  const dynAccel = sensors.accel_dyn_g;
  const chairMotionParts: string[] = [];
  if (rotation != null) chairMotionParts.push(`Chair rotation ${formatNumber(rotation, 1)} °/s`);
  if (dynAccel != null) chairMotionParts.push(`Dynamic accel ${formatNumber(dynAccel, 3)} g`);
  const chairSecondary = chairMotionParts.length ? chairMotionParts.join(' · ') : 'Chair movement unavailable';
  const occupancyReading = sensors.occupied === 1 ? 'Occupied · 1' : sensors.occupied === 0 ? 'Empty · 0' : 'Unknown';
  const lux = sensors.lux_estimate;
  const trackingEnabled = state.hardware.tracking.enabled;
  const trackerState = state.vision_runtime?.trackerState ?? null;
  // Why the chair link is down (hardware mode only): the adapter status plus its error and configuration hint.
  const chair = mode === 'hardware' ? state.chair : undefined;
  const chairLines: [string, string][] = [];
  if (chair && chair.status !== 'connected') {
    chairLines.push(['Connection', humanize(chair.status)]);
    if (chair.error) chairLines.push(['Error', chair.error]);
    if (chair.hint) chairLines.push(['Hint', chair.hint]);
  }
  const trackerLine = !trackingEnabled ? 'Tracking disabled' : trackerState == null ? 'Tracker state unavailable' : `Tracker: ${humanize(trackerState)}${state.vision_runtime?.cameraMoving ? ' · camera moving' : ''}`;
  const definitions: DeviceDefinition[] = [
    // The Smart Chair is reached through the chair_mqtt library, never a FocusGuard MQTT topic.
    { id: 'chair', title: 'Smart Chair', subtitle: 'ESP32-C3 · seat contact + MPU6050 · via chair_mqtt', Icon: Radio, topic: 'chair_mqtt · ChairClient', transport: 'chair_mqtt library', primary: occupancyReading === 'Unknown' ? 'Unavailable' : occupancyReading, secondary: chairSecondary, extra: chairLines },
    { id: 'dht11', title: 'Pi DHT11', subtitle: 'Raspberry Pi · temperature + humidity', Icon: Thermometer, transport: 'Raspberry Pi · local', primary: sensors.temperature_c == null && sensors.humidity_percent == null ? 'Unavailable' : [sensors.temperature_c == null ? 'Temperature unavailable' : `${formatNumber(sensors.temperature_c, 1)} °C`, sensors.humidity_percent == null ? 'Humidity unavailable' : `${formatNumber(sensors.humidity_percent)}% RH`].join(' · '), secondary: 'Temperature and humidity' },
    { id: 'microphone', title: 'Pi I2S microphone', subtitle: 'Raspberry Pi · level only, no recording', Icon: Mic, transport: 'Raspberry Pi · local', primary: sensors.noise_dbfs == null ? 'Unavailable' : `${formatNumber(sensors.noise_dbfs, 1)} dBFS`, secondary: sensors.noise_dbfs == null ? 'Sound level unavailable' : 'Uncalibrated level, not dB SPL' },
    { id: 'vision', title: 'Local vision', subtitle: pcCamera ? 'PC webcam · Python + MediaPipe' : state.hardware.profile === 'pi' ? 'Camera · Picamera2 + MediaPipe' : 'Camera · OpenCV + MediaPipe', Icon: Camera, transport: 'Local Python pipeline', primary: postureLabel(sensors.posture), secondary: `${formatNumber(sensors.confidence == null ? null : sensors.confidence * 100)}% landmark confidence · ${formatNumber(sensors.fps, 1)} FPS`, extra: [['Light', lux == null ? 'Light estimate unavailable' : `Light (estimate) ${formatNumber(lux, 0)} lux`], ['Tracking', trackerLine]] },
  ];
  const parts = [
    { id: 'servo', title: 'Pan servo', subtitle: 'Raspberry Pi · camera pan', Icon: Move },
    { id: 'buzzer', title: 'Buzzer', subtitle: 'Raspberry Pi · warning output', Icon: Volume2 },
  ].map(({ id, ...rest }) => ({ id, ...rest, part: state.hardware.parts[id] }));

  async function changeMode(next: DataMode) {
    if (next === mode) return;
    try { await modeMutation.mutateAsync(next); notify(next === 'hardware' ? 'Listening for real sensor data.' : 'Your demo workspace is ready.', 'success'); }
    catch (error) { notify(error instanceof Error ? error.message : 'Could not change the data source.', 'error'); }
  }

  return <div className="space-y-6">
    <Card className="flex flex-wrap items-center justify-between gap-4 p-5 sm:p-6">
      <div><h2 className="font-semibold text-stone-800">Data source</h2><p className="mt-2 max-w-2xl text-sm leading-relaxed text-stone-500">{pcCamera ? 'PC camera posture feeds the decision engine. Chair, environment and the buzzer remain simulated.' : mode === 'demo' ? 'The simulator feeds the same decision engine used by hardware.' : 'Reading the Pi sensors directly and the Smart Chair through chair_mqtt. Missing readings remain unavailable.'} Switching source saves and ends the current session.</p></div>
      <select aria-label="Data source" value={mode} disabled={modeMutation.isPending} onChange={(event) => changeMode(event.target.value as DataMode)} className="rounded-xl border border-stone-200 bg-[#f9faf5] px-4 py-3 text-sm font-medium text-stone-700 focus:border-[#9fb386] focus:outline-none focus:ring-2 focus:ring-[#dce7d0] disabled:opacity-50"><option value="demo">Demo workspace</option><option value="hardware">Real hardware</option></select>
    </Card>
    {modeMutation.error && <ErrorNotice error={modeMutation.error} />}
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">{[
      { label: 'MQTT broker', Icon: Wifi, value: healthLabel(health.mqtt) },
      { label: 'Smart Chair', Icon: Radio, value: healthLabel(health.chair) },
      { label: 'InfluxDB', Icon: Database, value: healthLabel(health.influxdb) },
      { label: 'AWS Bedrock', Icon: Sparkles, value: healthLabel(health.ai) },
      { label: 'Local journal', Icon: Database, value: 'SQLite · stored locally' },
    ].map(({ label, Icon, value }) => <div key={label} className="flex items-center gap-3 rounded-2xl border border-[#e5e7dc] bg-[#f2f4ed] px-4 py-4"><Icon size={18} className="shrink-0 text-[#84996b]" /><div><p className="text-sm font-medium text-stone-700">{label}</p><p className="mt-1 text-xs text-stone-500">{value}</p></div></div>)}</div>
    <div className="grid gap-5 xl:grid-cols-2">{definitions.map(({ id, title, subtitle, Icon, primary, secondary, transport, extra, topic }: DeviceDefinition) => {
      const device = state.devices.find((entry) => entry.id === id);
      const pcVision = pcCamera && id === 'vision';
      const online = pcVision ? sensors.vision_available && device?.status !== 'offline' : device?.status === 'online';
      const connected = pcVision ? online ? 'PC camera online' : 'PC camera unavailable' : device ? mode === 'demo' ? device.status === 'online' ? 'Simulated' : 'Simulated · offline' : humanize(device.status) : 'Awaiting data';
      const lastSeen = pcVision ? state.vision_last_seen ?? device?.last_seen : device?.last_seen;
      return <Card key={id} className="min-w-0 p-5 sm:p-6">
        <div className="flex flex-wrap items-center gap-3"><div className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#f0f3e9] text-[#819866]"><Icon size={22} /></div><div className="min-w-0 flex-1"><h3 className="font-semibold text-stone-800">{title}</h3><p className="mt-1 text-xs text-stone-500">{subtitle}</p></div><Badge tone={online ? 'good' : 'muted'}>{connected}</Badge></div>
        <dl className="my-6 grid gap-x-6 gap-y-5 sm:grid-cols-2">{[
          ['Latest reading', primary], ['Derived state', secondary], ...(extra ?? []), ['Last received', lastSeen ? formatTime(lastSeen) : pcVision ? 'No camera metadata yet' : mode === 'demo' ? 'Live simulation' : 'No packets yet'], ['Transport', pcVision ? 'Python pipeline · derived metadata' : mode === 'demo' ? 'Internal simulator' : transport],
        ].map(([label, value]) => <div key={label}><dt className="text-xs text-stone-400">{label}</dt><dd className="mt-1.5 break-words text-sm font-medium text-stone-600">{value}</dd></div>)}</dl>
        {(pcVision || topic) && <code className="block overflow-x-auto rounded-xl bg-[#f5f6f0] px-3 py-3 text-xs text-[#82916d]">{pcVision ? '/api/vision/status' : topic}</code>}
      </Card>;
    })}</div>
    <div className="grid gap-5 xl:grid-cols-2">{parts.map(({ id, title, subtitle, Icon, part }) => {
      const status = part?.status;
      return <Card key={id} className="min-w-0 p-5 sm:p-6">
        <div className="flex flex-wrap items-center gap-3"><div className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#f0f3e9] text-[#819866]"><Icon size={22} /></div><div className="min-w-0 flex-1"><h3 className="font-semibold text-stone-800">{title}</h3><p className="mt-1 text-xs text-stone-500">{subtitle}</p></div><Badge tone={status === 'ok' ? 'good' : status === 'stand_in' ? 'muted' : 'warning'}>{status ? humanize(status) : 'Unavailable'}</Badge></div>
        <dl className="my-6 grid gap-x-6 gap-y-5 sm:grid-cols-2">{[
          ['Status', status === 'stand_in' ? 'Simulated stand-in' : status ? humanize(status) : 'Unavailable'],
          ['Error', part?.error ?? 'None reported'],
          ...(id === 'buzzer' ? [['Requested', state.actuators.buzzer ? 'Active' : 'Off']] : [['Tracking', trackingEnabled ? 'Enabled' : 'Disabled']]),
        ].map(([label, value]) => <div key={label}><dt className="text-xs text-stone-400">{label}</dt><dd className="mt-1.5 break-words text-sm font-medium text-stone-600">{value}</dd></div>)}</dl>
      </Card>;
    })}</div>
    <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-lg font-semibold text-stone-800">One small, connected ecosystem</h2><span className="text-xs text-stone-400">Edge first. Cloud optional.</span></div>
    <Card className="p-5 sm:p-6">
      <div className="grid items-center gap-3 sm:grid-cols-2 xl:grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr]">{[
        { title: pcCamera ? 'Simulated chair + Pi sensors' : 'Smart Chair + Pi sensors', caption: 'Sensor metadata', Icon: Cpu }, { title: pcCamera ? 'Python backend + camera' : 'Local backend', caption: pcCamera ? 'MediaPipe pose + rules' : 'Vision + rules + buzzer', Icon: Camera }, { title: pcCamera ? 'Local HTTP + FastAPI' : 'MQTT + FastAPI', caption: 'Local messaging', Icon: Wifi }, { title: 'InfluxDB + Grafana', caption: 'Time-series analytics', Icon: Database },
      ].map(({ title, caption, Icon }, index) => <div key={title} className="contents">{index > 0 && <ArrowRight size={18} className="mx-auto hidden text-[#bbc4ad] xl:block" />}<div className="rounded-2xl border border-[#e7ebdf] bg-[#f8faf4] px-3 py-5 text-center"><Icon className="mx-auto mb-3 text-[#8c9f74]" size={22} /><p className="text-sm font-medium text-stone-700">{title}</p><p className="mt-1.5 text-xs text-stone-400">{caption}</p></div></div>)}</div>
      <div className="mt-6 flex gap-3 rounded-xl bg-[#f1f4ea] p-4 text-xs leading-relaxed text-stone-500"><ShieldCheck size={20} className="mt-0.5 shrink-0 text-[#8a9d73]" /><p>{pcCamera ? 'Python captures the PC webcam and runs MediaPipe, calibration and posture classification locally. The dashboard receives derived diagnostics; an optional debug preview streams local images without recording. Desk sensors and outputs are simulated.' : 'Hardware video is processed on the Raspberry Pi and never leaves it.'} The Pi drives the buzzer and pan servo directly. Optional cloud AI receives aggregate session statistics when you opt in.</p></div>
    </Card>
  </div>;
}
