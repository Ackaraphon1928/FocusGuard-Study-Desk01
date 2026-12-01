import type { ReportPersona } from '../client';
import { Badge, cx } from './ui';

const PERSONAS: Array<{ value: ReportPersona; title: string; summary: string }> = [
  { value: 'supportive', title: 'Supportive', summary: 'Warm reports, encouraging nudges.' },
  { value: 'asian_parent', title: 'Asian Parent Mode', summary: 'High expectations. Photos, more checks, unlimited Peeks, a cousin who always does better.' },
];

/** The two persona cards of P-03. Choosing one applies its preset on the server; the form then shows the result. */
export function PersonaPicker({ value, custom, disabled, onChoose }: { value: ReportPersona; custom: boolean; disabled?: boolean; onChoose: (persona: ReportPersona) => void }) {
  return <section className="grid gap-3">
    <div className="flex items-center justify-between gap-3">
      <h2 className="m-0 text-base font-semibold">Parenting style</h2>
      <Badge tone="muted">{custom ? 'Custom' : 'Preset'}</Badge>
    </div>
    <div role="radiogroup" aria-label="Parenting style" className="grid gap-3 sm:grid-cols-2">
      {PERSONAS.map(persona => <label key={persona.value} className={cx(
        'relative grid min-h-11 cursor-pointer content-start gap-1.5 rounded-xl border bg-surface p-4 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-pine',
        value === persona.value ? 'border-pine bg-sage-light' : 'border-line hover:bg-sage-light',
        disabled && 'opacity-60',
      )}>
        <input type="radio" name="report_persona" value={persona.value} checked={value === persona.value} disabled={disabled} onChange={() => onChoose(persona.value)} className="sr-only" />
        <b className="text-[15px] font-semibold text-ink">{persona.title}</b>
        <small className="text-[13px] leading-5 text-muted-strong">{persona.summary}</small>
      </label>)}
    </div>
  </section>;
}
