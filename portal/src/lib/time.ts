/** Times are stored in UTC and shown in the household zone (spec: default Asia/Bangkok). */

function formatter(timeZone: string, options: Intl.DateTimeFormatOptions, locale = 'en-GB'): Intl.DateTimeFormat {
  return new Intl.DateTimeFormat(locale, { timeZone, ...options });
}

function parts(date: Date, timeZone: string): Record<string, number> {
  const result: Record<string, number> = {};
  for (const part of formatter(timeZone, {
    hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
  }, 'en-US').formatToParts(date)) {
    if (part.type !== 'literal') result[part.type] = Number(part.value);
  }
  return result;
}

/** Minutes the zone is ahead of UTC at this instant. */
function offsetMinutes(date: Date, timeZone: string): number {
  const p = parts(date, timeZone);
  const asUtc = Date.UTC(p.year!, p.month! - 1, p.day!, p.hour!, p.minute!, p.second!);
  return (asUtc - Math.floor(date.getTime() / 1000) * 1000) / 60000;
}

/** Read a `datetime-local` value ("2026-12-01T17:00") as a wall-clock time in `timeZone`. Null when it isn't one. */
export function zonedInputToUtc(local: string, timeZone: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(local);
  if (!match) return null;
  const wall = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]), Number(match[4]), Number(match[5]));
  // Two passes settle the offset across a daylight-saving change.
  let guess = wall - offsetMinutes(new Date(wall), timeZone) * 60000;
  guess = wall - offsetMinutes(new Date(guess), timeZone) * 60000;
  return new Date(guess);
}

/** A UTC instant as a `datetime-local` value in `timeZone`. */
export function utcToZonedInput(iso: string | Date, timeZone: string): string {
  const p = parts(typeof iso === 'string' ? new Date(iso) : iso, timeZone);
  const two = (value: number) => String(value).padStart(2, '0');
  return `${p.year}-${two(p.month!)}-${two(p.day!)}T${two(p.hour!)}:${two(p.minute!)}`;
}

function valid(value: string | null | undefined): Date | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** "17:42". Missing data reads "No reading", never 00:00. */
export function formatClock(value: string | null | undefined, timeZone: string): string {
  const date = valid(value);
  return date ? formatter(timeZone, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(date) : 'No reading';
}

/** "Mon 1 Dec". */
export function formatDay(value: string | null | undefined, timeZone: string): string {
  const date = valid(value);
  if (!date) return 'No reading';
  return formatter(timeZone, { weekday: 'short', day: 'numeric', month: 'short' }).format(date).replace(',', '');
}

/** "Mon 1 Dec, 17:42". */
export function formatDayTime(value: string | null | undefined, timeZone: string): string {
  const date = valid(value);
  return date ? `${formatDay(value, timeZone)}, ${formatClock(value, timeZone)}` : 'No reading';
}

/** "2026-12-02": the calendar day in `timeZone`, for grouping. */
export function dayKey(value: string | Date, timeZone: string): string {
  return utcToZonedInput(value, timeZone).slice(0, 10);
}
