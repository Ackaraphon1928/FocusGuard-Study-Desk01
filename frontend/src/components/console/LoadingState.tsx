import { Card } from './Card';
import { Skeleton } from './Skeleton';

export type LoadingVariant =
  | 'page'
  | 'desk'
  | 'sensors'
  | 'history'
  | 'chart'
  | 'rows'
  | 'session'
  | 'assignment'
  | 'guardian'
  | 'settings'
  | 'card'
  | 'capture'
  | 'diagnostics';

function CardSkeleton({ lines = 2, hasAction = true }: { lines?: number; hasAction?: boolean }) {
  return (
    <Card className="grid gap-4 p-5 sm:p-6">
      <Skeleton className="h-6 w-48" />
      <div className="grid gap-2">
        {Array.from({ length: lines }, (_, index) => (
          <Skeleton key={index} className={index === lines - 1 ? 'h-4 w-2/3' : 'h-4 w-full'} />
        ))}
      </div>
      {hasAction && <Skeleton className="h-12 w-36" />}
    </Card>
  );
}

function RowsSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div className="divide-y divide-line">
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="flex min-h-14 items-center justify-between gap-4 px-5 py-3.5">
          <div className="grid flex-1 gap-2">
            <Skeleton className="h-4 w-48 max-w-full" />
            <Skeleton className="h-3.5 w-36 max-w-full" />
          </div>
          <Skeleton className="h-6 w-20 rounded-md" />
        </div>
      ))}
    </div>
  );
}

function ChartSkeleton() {
  return (
    <div className="grid h-52 content-end gap-3 pt-4">
      <div className="flex h-40 items-end gap-3 px-2">
        {[42, 68, 52, 85, 60, 74, 48, 62].map((pct, index) => (
          <Skeleton key={index} className="flex-1 rounded-t-md" style={{ height: `${pct}%` }} />
        ))}
      </div>
      <Skeleton className="h-3 w-full" />
    </div>
  );
}

/**
 * Layout-matched skeleton placeholder for loading surfaces.
 * Keeps `role="status"` and screen-reader label while preserving page geometry.
 */
export function LoadingState({
  message = 'Loading…',
  variant = 'page',
}: {
  message?: string;
  variant?: LoadingVariant;
}) {
  let body: React.ReactNode;

  switch (variant) {
    case 'chart':
      body = <ChartSkeleton />;
      break;

    case 'rows':
      body = <RowsSkeleton count={4} />;
      break;

    case 'card':
      body = <CardSkeleton lines={2} hasAction />;
      break;

    case 'diagnostics':
      body = (
        <div className="mt-4 grid gap-x-8 gap-y-5 sm:grid-cols-2">
          {Array.from({ length: 5 }, (_, index) => (
            <div key={index} className="grid gap-2">
              <Skeleton className="h-4 w-32" />
              <Skeleton className="h-6 w-24" />
            </div>
          ))}
        </div>
      );
      break;

    case 'desk':
      body = (
        <div className="grid gap-6">
          <Card className="flex flex-wrap items-center justify-between gap-4 p-5 sm:p-6">
            <div className="grid gap-2.5">
              <Skeleton className="h-6 w-24 rounded-md" />
              <Skeleton className="h-14 w-44" />
              <Skeleton className="h-4 w-52" />
            </div>
            <div className="flex gap-2">
              <Skeleton className="h-12 w-32" />
              <Skeleton className="h-12 w-24" />
            </div>
          </Card>
          <div className="grid gap-6 lg:grid-cols-2">
            <CardSkeleton lines={2} hasAction={false} />
            <CardSkeleton lines={3} hasAction={false} />
          </div>
          <div className="grid gap-3">
            <Skeleton className="h-5 w-20" />
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {Array.from({ length: 4 }, (_, index) => (
                <Card key={index} className="grid gap-2 p-4">
                  <Skeleton className="h-3.5 w-20" />
                  <Skeleton className="h-8 w-16" />
                  <Skeleton className="h-3 w-24" />
                </Card>
              ))}
            </div>
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <CardSkeleton lines={4} hasAction={false} />
            <CardSkeleton lines={3} hasAction={false} />
          </div>
        </div>
      );
      break;

    case 'sensors':
      body = (
        <div className="grid gap-6">
          <Card className="px-5">
            <div className="divide-y divide-line">
              {Array.from({ length: 6 }, (_, index) => (
                <div key={index} className="flex items-center justify-between gap-4 py-4">
                  <div className="grid gap-2">
                    <Skeleton className="h-4 w-44" />
                    <Skeleton className="h-3.5 w-60 max-w-full" />
                  </div>
                  <Skeleton className="h-6 w-20 rounded-md" />
                </div>
              ))}
            </div>
          </Card>
          <div className="flex flex-wrap gap-3">
            <Skeleton className="h-10 w-40" />
            <Skeleton className="h-10 w-36" />
          </div>
        </div>
      );
      break;

    case 'history':
      body = (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <Skeleton className="h-9 w-40" />
            <Skeleton className="h-10 w-56" />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="p-5 lg:col-span-2">
              <Skeleton className="h-5 w-36" />
              <Skeleton className="mt-2 h-4 w-48" />
              <ChartSkeleton />
            </Card>
            <Card className="p-5">
              <Skeleton className="h-5 w-32" />
              <ChartSkeleton />
            </Card>
            <Card className="p-5">
              <Skeleton className="h-5 w-32" />
              <ChartSkeleton />
            </Card>
          </div>
          <Card className="overflow-hidden">
            <RowsSkeleton count={3} />
          </Card>
        </div>
      );
      break;

    case 'session':
      body = (
        <div className="space-y-6">
          <Skeleton className="h-9 w-72 max-w-full" />
          <Card className="p-5 sm:p-6">
            <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2">
              {Array.from({ length: 8 }, (_, index) => (
                <div key={index} className="flex items-center justify-between border-b border-line py-2">
                  <Skeleton className="h-4 w-32" />
                  <Skeleton className="h-4 w-16" />
                </div>
              ))}
            </div>
          </Card>
          <CardSkeleton lines={3} hasAction />
        </div>
      );
      break;

    case 'assignment':
      body = (
        <div className="grid gap-5">
          <Skeleton className="h-11 w-24" />
          <Card className="grid gap-5 p-6">
            <div className="flex items-center justify-between gap-3">
              <Skeleton className="h-9 w-56" />
              <Skeleton className="h-6 w-20 rounded-md" />
            </div>
            <Skeleton className="h-16 w-48" />
            <Skeleton className="h-3.5 w-full rounded-full" />
          </Card>
          <CardSkeleton lines={2} hasAction={false} />
          <Card className="flex flex-wrap justify-between gap-3 p-5">
            <Skeleton className="h-12 w-32" />
            <Skeleton className="h-12 w-32" />
          </Card>
        </div>
      );
      break;

    case 'guardian':
      body = (
        <div className="grid gap-5">
          <Skeleton className="h-11 w-24" />
          <div className="grid gap-2">
            <Skeleton className="h-9 w-64 max-w-full" />
            <Skeleton className="h-4 w-80 max-w-full" />
          </div>
          <Skeleton className="h-12 w-full rounded-xl" />
          <CardSkeleton lines={3} hasAction={false} />
          <CardSkeleton lines={4} hasAction={false} />
        </div>
      );
      break;

    case 'settings':
      body = (
        <div className="space-y-6">
          <Card className="p-5 sm:p-6">
            <Skeleton className="h-6 w-36" />
            <Skeleton className="mt-2 h-4 w-72 max-w-full" />
            <div className="mt-6 grid gap-x-8 gap-y-6 sm:grid-cols-2">
              {Array.from({ length: 6 }, (_, index) => (
                <div key={index} className="grid gap-2">
                  <Skeleton className="h-4 w-36" />
                  <Skeleton className="h-11 w-40" />
                  <Skeleton className="h-3 w-52 max-w-full" />
                </div>
              ))}
            </div>
          </Card>
          <Skeleton className="h-14 w-full rounded-2xl" />
        </div>
      );
      break;

    case 'capture':
      body = (
        <div className="mx-auto grid max-w-3xl gap-4">
          <Skeleton className="h-12 w-full rounded-xl" />
          <Skeleton className="h-9 w-52" />
          <Skeleton className="aspect-[4/3] w-full rounded-xl" />
          <div className="flex gap-2">
            <Skeleton className="h-12 w-32" />
            <Skeleton className="h-12 w-32" />
          </div>
        </div>
      );
      break;

    case 'page':
    default:
      body = (
        <div className="grid gap-6">
          <Skeleton className="h-9 w-52" />
          <CardSkeleton lines={2} hasAction />
          <CardSkeleton lines={3} hasAction={false} />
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
