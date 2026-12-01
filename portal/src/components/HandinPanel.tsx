import { FileText } from 'lucide-react';
import type { Completion, HandinDownload, HandinVerdict } from '../client';
import { Badge, Card, LoadingState } from './ui';

const completion: Record<Completion, string> = {
  EMPTY: 'Empty',
  PARTIAL: 'Partly complete',
  MOSTLY: 'Mostly complete',
  COMPLETE: 'Complete',
  UNCLEAR: 'Unclear',
  SELF_REPORTED: 'Marked as done',
};

const IMAGE_EXT = /\.(png|jpe?g|gif|webp|avif|heic|bmp)$/i;

function isImageFile(file: HandinDownload, method: HandinVerdict['method'] | undefined): boolean {
  return method === 'photo' || IMAGE_EXT.test(file.name);
}

export function HandinPanel({
  verdict,
  files = [],
  loadingFiles = false,
}: {
  verdict: HandinVerdict | null;
  files?: HandinDownload[];
  loadingFiles?: boolean;
}) {
  const strength = verdict?.method === 'photo' ? 'AI-checked photo'
    : verdict?.method === 'file' ? 'AI-checked file' : 'Self-reported';
  return <section aria-label="Hand-in">
    <Card className="grid gap-3 p-4 sm:p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="m-0 mr-auto text-base font-semibold">Hand-in</h2>
        {verdict && <Badge tone={verdict.method === 'mark_done' ? 'muted' : 'good'}>{strength}</Badge>}
        {verdict?.late && <Badge tone="warning">Late</Badge>}
      </div>
      {verdict ? <>
        {loadingFiles && files.length === 0 && <LoadingState variant="thumbnails" message="Loading hand-in files…" />}
        {files.length > 0 && <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {files.map((file, index) => (
            <a
              key={file.name}
              href={file.url}
              target="_blank"
              rel="noreferrer"
              className="block overflow-hidden rounded-lg border border-line bg-canvas focus-visible:outline-2 focus-visible:outline-pine"
            >
              {isImageFile(file, verdict.method) ? (
                <img
                  src={file.url}
                  alt={`Hand-in page ${index + 1}`}
                  loading="lazy"
                  referrerPolicy="no-referrer"
                  className="aspect-[4/3] w-full object-contain"
                />
              ) : (
                <div className="flex aspect-[4/3] flex-col items-center justify-center gap-2 p-3 text-center text-ink">
                  <FileText aria-hidden className="size-6 shrink-0 text-pine" />
                  <span className="w-full truncate text-xs font-medium">{file.name}</span>
                </div>
              )}
            </a>
          ))}
        </div>}
        <p className="m-0 text-sm font-semibold">
          {completion[verdict.completion]}{verdict.confidence == null ? '' : ` (${verdict.confidence.toFixed(2)})`}
        </p>
        {verdict.evidence && <p className="m-0 text-sm leading-6 text-muted-strong">{verdict.evidence}</p>}
      </> : <p className="m-0 text-sm text-muted-strong">No hand-in was recorded.</p>}
    </Card>
  </section>;
}
