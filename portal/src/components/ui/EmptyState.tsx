import type { ReactNode } from 'react';

export function EmptyState({ title, description, action }: { title: string; description?: string; action?: ReactNode }) {
  return <div className="px-6 py-14 text-center">
    <h3 className="text-base font-semibold text-ink">{title}</h3>
    {description && <p className="mx-auto mt-3 max-w-md text-sm leading-7 text-muted-strong">{description}</p>}
    {action && <div className="mt-6 flex justify-center">{action}</div>}
  </div>;
}
