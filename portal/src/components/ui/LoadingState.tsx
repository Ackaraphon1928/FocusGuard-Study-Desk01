import { LoaderCircle } from 'lucide-react';

export function LoadingState({ message = 'Loading…' }: { message?: string }) {
  return <div className="flex min-h-52 flex-col items-center justify-center gap-4 p-8 text-sm text-muted-strong" role="status">
    <LoaderCircle aria-hidden className="size-6 animate-spin text-pine motion-reduce:animate-none" />{message}
  </div>;
}
