import { Camera, Check, Info, ShieldCheck } from 'lucide-react';
import { formatNumber } from '../lib/format';
import { postureNames, visionSourceNames } from '../lib/studyConditions';
import type { DeskState } from '../lib/types';
import { Badge, Card } from './ui';

export function DeskIllustration({ state }: {state: DeskState}) {
  const { sensors, actuators } = state;
  const valid = sensors.posture !== 'UNKNOWN' && sensors.posture !== 'NO_PERSON';
  const transform = sensors.posture === 'SLOUCH' ? 'translate(9 9) rotate(7 125 100)' : sensors.posture === 'LEAN_FORWARD' ? 'translate(15 3) rotate(13 125 100)' : sensors.posture === 'LEAN_LEFT_RIGHT' ? 'translate(-10 0) rotate(-12 125 100)' : '';
  const PoseIcon = valid ? Check : Info;
  return <Card className="flex min-w-0 flex-col p-5 sm:p-6">
    <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="flex items-center gap-2 text-sm font-semibold"><Camera className="size-4 text-pine" aria-hidden="true" />Camera posture</h3><Badge tone="muted">{visionSourceNames[state.vision_source]}</Badge></div>
    <div className="flex min-h-36 flex-1 flex-wrap items-center gap-x-3 py-2">
      <svg viewBox="0 0 280 185" className="h-36 min-w-28 flex-1 fill-none stroke-[1.3]" role="img" aria-label={`${postureNames[sensors.posture]} illustration`}>
        <ellipse cx="139" cy="164" rx="105" ry="10" fill="#f3f4ee" />
        <path d="M132 30v120M80 95h104" stroke="#cad5c1" strokeDasharray="3 4" />
        {actuators.lamp_percent > 0 && <path d="m218 72-32 46h67l-26-46Z" fill="#f5efd2" opacity=".7" />}
        <path d="m49 113 113-16 79 17-114 20-78-21Z" fill="#e9ebdf" stroke="#c8cebc" />
        <path d="M57 117v43m172-43v43m-100-25v35" stroke="#b7c0aa" strokeWidth="4" />
        <path d="M169 58h44v39h-44z" fill="#f5f6ee" stroke="#a8b79c" /><path d="M173 62h36v30h-36z" fill="#dce8d0" stroke="#8fa47f" />
        <path d="M191 97v10m-8 1h17" stroke="#a0b18c" strokeWidth="2" /><path d="m158 113 29-4 13 4-29 5-13-5Z" fill="#f5f6ee" stroke="#a8b79c" />
        <path d="m226 110-3-24 14-15-12-14M217 72l19-5 6 8-22 5-3-8Z" stroke="#95a67e" />
        <path d="M91 124v31m30-22v24M81 160h48" stroke="#b2bfa0" strokeWidth="3" /><path d="M81 116q19-9 47 2l-3 13q-28-7-43-3Z" fill="#f5f6ee" stroke="#a8b79c" />
        {valid && <>
          <g transform={transform} stroke={sensors.posture === 'GOOD' ? '#6f8e62' : '#a28243'} strokeWidth="3" strokeLinecap="round"><circle cx="121" cy="55" r="12" fill="#c5d8ad" strokeWidth="1.2" /><path d="m120 69-5 24 8 19m-6-39 22 17 16 3m-36-13-21 12 1 20" /><circle cx="118" cy="76" r="3" fill="#c5d8ad" strokeWidth="1.2" /><circle cx="137" cy="89" r="3" fill="#c5d8ad" strokeWidth="1.2" /></g>
          <g stroke="#6f8e62" strokeWidth="3" strokeLinecap="round"><path d="m121 110 12 17 12 23m-25-34-16 17-2 24" /><circle cx="132" cy="128" r="3" fill="#c5d8ad" strokeWidth="1.2" /><circle cx="104" cy="133" r="3" fill="#c5d8ad" strokeWidth="1.2" /></g>
        </>}
      </svg>
      <div className="min-w-24 py-2">
        <p className="text-base font-semibold tracking-tight text-ink">{postureNames[sensors.posture]}</p>
        <code className="mt-1.5 inline-block rounded bg-sage-light px-1.5 py-1 text-xs font-medium text-pine">{sensors.posture}</code>
        <p className="mt-2 flex items-center gap-1.5 text-xs text-muted"><PoseIcon className="size-3.5 shrink-0" aria-hidden="true" />{valid && sensors.confidence != null ? `${formatNumber(sensors.confidence * 100)}% confidence` : sensors.posture === 'NO_PERSON' ? 'Camera sees an empty frame' : sensors.vision_available ? 'Classification unavailable' : 'Vision unavailable'}</p>
      </div>
    </div>
    <div className="flex flex-wrap items-center justify-between gap-1 border-t border-line/60 pt-3 text-xs text-muted"><span className="inline-flex items-center gap-1"><ShieldCheck className="size-3.5" aria-hidden="true" />Local posture illustration</span>{sensors.vision_available && sensors.fps != null && <span>{formatNumber(sensors.fps, 1)} FPS</span>}</div>
  </Card>;
}
