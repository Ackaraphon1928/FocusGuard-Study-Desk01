import type { ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';
import { Card } from './Card';

export function StatCard({ label, value, caption, icon: Icon }: { label: string; value: ReactNode; caption?: string; icon?: LucideIcon }) {
  return <Card className="p-5">
    <div className="flex items-center gap-2 text-xs text-muted-strong">{Icon && <Icon aria-hidden className="size-4 text-sage" />}{label}</div>
    <div className="mt-4 text-3xl font-semibold tracking-tight tabular-nums">{value}</div>
    {caption && <p className="mt-2 text-xs leading-5 text-muted-strong">{caption}</p>}
  </Card>;
}
