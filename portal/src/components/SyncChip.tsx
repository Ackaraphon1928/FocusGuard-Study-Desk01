import { Badge } from './ui';

/** Whether the desk has confirmed a change. `waiting_for_desk` is normal while the desk is offline. */
export function SyncChip({ sync, appliedLabel = 'Applied on the desk' }: { sync: 'waiting_for_desk' | 'synced' | 'applied'; appliedLabel?: string }) {
  return sync === 'waiting_for_desk'
    ? <Badge tone="warning" dot>Waiting for the desk</Badge>
    : <Badge tone="good" dot>{appliedLabel}</Badge>;
}
