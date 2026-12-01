import { Card } from './Card';
import { Skeleton } from './Skeleton';

export type LoadingVariant =
  | 'page'
  | 'shell'
  | 'setup'
  | 'home'
  | 'rows'
  | 'assignments'
  | 'form'
  | 'live'
  | 'report'
  | 'rules'
  | 'thumbnails';

function RowsSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div className="divide-y divide-line">
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="flex min-h-14 items-center justify-between gap-4 px-4 py-3 sm:px-5">
          <div className="grid flex-1 gap-2">
            <Skeleton className="h-4 w-44 max-w-full" />
            <Skeleton className="h-3.5 w-32 max-w-full" />
          </div>
          <Skeleton className="h-6 w-20 rounded-md" />
        </div>
      ))}
    </div>
  );
}

function CardSkeleton({ lines = 3 }: { lines?: number }) {
  return (
    <Card className="grid gap-3 p-4 sm:p-5">
      <Skeleton className="h-5 w-40" />
      <div className="grid gap-2">
        {Array.from({ length: lines }, (_, index) => (
          <Skeleton key={index} className={index === lines - 1 ? 'h-4 w-2/3' : 'h-4 w-full'} />
        ))}
      </div>
    </Card>
  );
}

/** Layout-matched skeleton placeholder for loading surfaces. */
export function LoadingState({
  message = 'Loading…',
  variant = 'page',
}: {
  message?: string;
  variant?: LoadingVariant;
}) {
  let body: React.ReactNode;

  switch (variant) {
    case 'rows':
      body = (
        <Card className="overflow-hidden">
          <RowsSkeleton count={3} />
        </Card>
      );
      break;

    case 'thumbnails':
      body = (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          <Skeleton className="aspect-[4/3] w-full rounded-lg" />
          <Skeleton className="aspect-[4/3] w-full rounded-lg" />
        </div>
      );
      break;

    case 'shell':
      body = (
        <div className="min-h-dvh">
          <div className="flex h-[61px] items-center gap-3 border-b border-line bg-surface px-4 md:px-6">
            <Skeleton className="h-6 w-28" />
            <div className="hidden gap-2 md:flex">
              <Skeleton className="h-9 w-16" />
              <Skeleton className="h-9 w-24" />
              <Skeleton className="h-9 w-16" />
            </div>
            <span className="grow" />
            <Skeleton className="size-9 rounded-lg" />
            <Skeleton className="size-9 rounded-lg" />
          </div>
          <div className="mx-auto grid w-full max-w-3xl gap-5 px-4 py-5 md:px-6 md:py-8">
            <CardSkeleton lines={3} />
            <Card className="overflow-hidden">
              <RowsSkeleton count={3} />
            </Card>
          </div>
        </div>
      );
      break;

    case 'setup':
      body = (
        <div className="mx-auto grid min-h-dvh w-full max-w-md content-start gap-5 px-5 py-10">
          <Skeleton className="h-7 w-32" />
          <Skeleton className="h-7 w-48" />
          <div className="grid gap-4">
            <Skeleton className="h-11 w-full" />
            <Skeleton className="h-11 w-full" />
            <div className="h-px bg-line" />
            <Skeleton className="h-11 w-full" />
            <Skeleton className="h-11 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        </div>
      );
      break;

    case 'home':
      body = (
        <div className="grid gap-5">
          <Card className="grid gap-3 p-4 sm:p-5">
            <div className="flex items-center justify-between gap-2">
              <Skeleton className="h-5 w-32" />
              <Skeleton className="h-6 w-20 rounded-md" />
            </div>
            <Skeleton className="h-7 w-52" />
            <Skeleton className="h-3 w-full rounded-full" />
            <Skeleton className="h-4 w-36" />
          </Card>
          <div className="grid gap-2.5">
            <Skeleton className="h-5 w-28" />
            <Card className="overflow-hidden">
              <RowsSkeleton count={2} />
            </Card>
          </div>
          <Skeleton className="h-12 w-full rounded-lg" />
        </div>
      );
      break;

    case 'assignments':
      body = (
        <div className="grid gap-5">
          <div className="grid gap-2.5">
            <Skeleton className="h-5 w-36" />
            <Card className="overflow-hidden">
              <RowsSkeleton count={3} />
            </Card>
          </div>
          <div className="grid gap-2.5">
            <Skeleton className="h-5 w-28" />
            <Card className="overflow-hidden">
              <RowsSkeleton count={2} />
            </Card>
          </div>
        </div>
      );
      break;

    case 'form':
      body = (
        <div className="grid gap-5">
          <div className="flex items-center justify-between">
            <Skeleton className="h-7 w-40" />
            <Skeleton className="h-11 w-20" />
          </div>
          <Skeleton className="h-12 w-full rounded-lg" />
          <Skeleton className="h-11 w-full" />
          <div className="grid gap-3 sm:grid-cols-2">
            <Skeleton className="h-11 w-full" />
            <Skeleton className="h-11 w-full" />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <Skeleton className="h-11 w-full" />
            <Skeleton className="h-11 w-full" />
          </div>
          <Skeleton className="h-12 w-full" />
        </div>
      );
      break;

    case 'live':
      body = (
        <div className="grid gap-5">
          <div className="grid gap-2">
            <div className="flex items-center gap-3">
              <Skeleton className="h-7 w-48" />
              <Skeleton className="h-6 w-20 rounded-md" />
            </div>
            <Skeleton className="h-4 w-36" />
          </div>
          <Card className="grid gap-4 p-4 sm:p-5">
            <Skeleton className="h-9 w-28" />
            <Skeleton className="h-3.5 w-full rounded-full" />
          </Card>
          <CardSkeleton lines={2} />
          <Card className="overflow-hidden">
            <RowsSkeleton count={4} />
          </Card>
        </div>
      );
      break;

    case 'report':
      body = (
        <div className="grid gap-5">
          <div className="grid gap-2">
            <div className="flex items-center justify-between gap-3">
              <Skeleton className="h-7 w-52" />
              <Skeleton className="h-6 w-24 rounded-md" />
            </div>
            <Skeleton className="h-4 w-64 max-w-full" />
          </div>
          <CardSkeleton lines={2} />
          <Card className="grid gap-3 p-4 sm:p-5">
            <Skeleton className="h-5 w-36" />
            <Skeleton className="h-3 w-full rounded-full" />
            {Array.from({ length: 6 }, (_, index) => (
              <div key={index} className="flex justify-between border-b border-line py-2.5 last:border-b-0">
                <Skeleton className="h-4 w-28" />
                <Skeleton className="h-4 w-16" />
              </div>
            ))}
          </Card>
          <CardSkeleton lines={3} />
        </div>
      );
      break;

    case 'rules':
      body = (
        <div className="grid gap-5">
          <div className="flex items-center gap-3">
            <Skeleton className="h-7 w-48" />
            <Skeleton className="h-6 w-28 rounded-md" />
          </div>
          <Card className="grid gap-3 p-4 sm:p-5">
            <Skeleton className="h-5 w-32" />
            <div className="grid gap-3 sm:grid-cols-2">
              <Skeleton className="h-24 w-full rounded-xl" />
              <Skeleton className="h-24 w-full rounded-xl" />
            </div>
          </Card>
          <Card className="divide-y divide-line px-5 py-1">
            {Array.from({ length: 4 }, (_, index) => (
              <div key={index} className="flex items-center justify-between gap-4 py-4">
                <div className="grid flex-1 gap-1.5">
                  <Skeleton className="h-4 w-48 max-w-full" />
                  <Skeleton className="h-3 w-72 max-w-full" />
                </div>
                <Skeleton className="h-7 w-12 rounded-full" />
              </div>
            ))}
          </Card>
          <Skeleton className="h-12 w-full" />
        </div>
      );
      break;

    case 'page':
    default:
      body = (
        <div className="grid gap-5">
          <Skeleton className="h-7 w-48" />
          <CardSkeleton lines={3} />
          <CardSkeleton lines={2} />
        </div>
      );
      break;
  }

  return (
    <div role="status" aria-busy="true">
      <span className="sr-only">{message}</span>
      {body}
    </div>
  );
}
