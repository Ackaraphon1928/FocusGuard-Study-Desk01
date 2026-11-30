/**
 * Even ticks from 0 for bar charts: a step of 1, 2 or 5 × 10^n, about four intervals, never finer than minStep
 * (1 for whole-number axes, so labels never repeat after rounding).
 */
export function barTicks(max: number, minStep = 0): number[] {
  const target = Math.max(max, 1) / 4;
  const magnitude = 10 ** Math.floor(Math.log10(target));
  const step = Math.max(minStep, [1, 2, 5, 10].map(m => m * magnitude).find(candidate => candidate >= target) ?? 10 * magnitude);
  const top = Math.max(step, Math.ceil(Math.max(max, 1) / step) * step);
  return Array.from({ length: Math.round(top / step) + 1 }, (_, index) => +(index * step).toFixed(6));
}
