import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Camera, Plus } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import type { HandinView } from '../client';
import {
  captureHandinPageMutation, deleteHandinPageMutation, getHandinPreviewOptions, getHandinQueryKey,
  listAssignmentsQueryKey, submitHandinMutation,
} from '../client/@tanstack/react-query.gen';
import { LockBanner } from '../components/assignments';
import { Button, buttonClasses, Card, ErrorNotice, LoadingState } from '../components/console';
import { ApiError } from '../lib/api';
import { handinClientError, useHandin } from '../lib/queries';
import { notifyError } from '../lib/toast';
import { HandinCancel } from './HandinPage';

function LivePreview() {
  const image = useRef<HTMLImageElement>(null);
  const preview = useQuery({
    ...getHandinPreviewOptions({ parseAs: 'blob' }),
    retry: false,
    gcTime: 0,
    refetchInterval: query => handinClientError(query.state.error) ? false : 500,
  });
  useEffect(() => {
    if (!preview.data || !image.current || !URL.createObjectURL) return;
    const url = URL.createObjectURL(preview.data);
    image.current.src = url;
    return () => URL.revokeObjectURL(url);
  }, [preview.data]);
  return <div className="relative grid aspect-[3/2] min-h-52 place-items-center overflow-hidden rounded-xl border border-line bg-neutral-bg sm:aspect-video">
    {preview.data
      ? <img ref={image} alt="Live preview of the desk area" className="size-full object-contain" />
      : <p className="m-4 text-center text-sm text-muted-strong">Waiting for the camera preview…</p>}
    {preview.data && <div aria-hidden className="pointer-events-none absolute inset-y-6 inset-x-1/4 rounded-md border-2 border-dashed border-lime" />}
  </div>;
}

function Capture({ handin }: { handin: HandinView }) {
  const id = handin.handin_id;
  const assignmentId = handin.assignment_id;
  const path = `/assignments/${assignmentId}/handin?draft=${encodeURIComponent(id)}`;
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [review, setReview] = useState<number | null>(null);
  const [shooting, setShooting] = useState(true);
  const [frameError, setFrameError] = useState(false);
  const capture = useMutation(captureHandinPageMutation());
  const remove = useMutation(deleteHandinPageMutation());
  const submit = useMutation(submitHandinMutation());
  const busy = capture.isPending || remove.isPending || submit.isPending;
  const key = getHandinQueryKey({ path: { handin_id: id } });
  const canCapture = shooting && handin.pages < 5;

  function reportError(error: unknown) {
    notifyError(error instanceof ApiError ? error.message : "Couldn't reach the desk. Try again.");
  }

  async function take() {
    setFrameError(false);
    try {
      const captured = await capture.mutateAsync({ path: { handin_id: id } });
      queryClient.setQueryData(key, captured);
      setReview(captured.pages);
    } catch (error) {
      if (error instanceof ApiError && error.status === 422) setFrameError(true);
      else reportError(error);
    }
  }

  async function retake(number: number) {
    try {
      await remove.mutateAsync({ path: { handin_id: id, n: number } });
      queryClient.setQueryData(key, { ...handin, pages: handin.pages - 1 });
      setReview(null);
      setShooting(true);
    } catch (error) { reportError(error); }
  }

  async function finish() {
    try {
      const saved = await submit.mutateAsync({ path: { handin_id: id }, body: {} });
      queryClient.setQueryData(key, saved);
      void queryClient.invalidateQueries({ queryKey: listAssignmentsQueryKey() });
      navigate(path, { replace: true });
    } catch (error) { reportError(error); }
  }

  return <div className="mx-auto grid max-w-3xl gap-4">
    <LockBanner detail="handing in · the timer has stopped" />
    <h1 className="type-display-l">
      {review !== null ? `Review page ${review}` : canCapture ? `Hold page ${handin.pages + 1} in the box` : 'Review your pages'}
    </h1>
    {review !== null || !canCapture
      ? <Card className="grid gap-3 p-3">
        <img
          key={review ?? handin.pages}
          src={`/api/handin/${encodeURIComponent(id)}/pages/${review ?? handin.pages}`}
          alt={`Hand-in page ${review ?? handin.pages}`}
          className="max-h-[52dvh] w-full rounded-lg bg-neutral-bg object-contain"
        />
      </Card>
      : <LivePreview />}
    {canCapture && review === null && <p className="m-0 text-sm leading-6 text-muted-strong">
      The camera is paused at its current angle. Move the page into view. The preview stays on this desk.
    </p>}
    {frameError && <ErrorNotice tone="warning">Move the page into the frame</ErrorNotice>}
    <p className="m-0 text-sm tabular-nums text-muted-strong">{handin.pages} of up to 5 pages</p>
    <div className="flex flex-wrap items-center gap-2">
      {review !== null ? <>
        <Button variant="secondary" touch disabled={busy} onClick={() => { void retake(review); }}>Retake</Button>
        <Button touch disabled={busy} onClick={() => { setReview(null); setShooting(false); }}>Use photo</Button>
      </> : <>
        {canCapture && <Button touch disabled={busy} onClick={() => { void take(); }}><Camera aria-hidden /> Capture</Button>}
        {!shooting && handin.pages < 5 && <Button variant="secondary" touch disabled={busy} onClick={() => setShooting(true)}>
          <Plus aria-hidden /> Add page
        </Button>}
        {handin.pages > 0 && <Button touch disabled={busy} onClick={() => { void finish(); }}>Hand in</Button>}
      </>}
      <HandinCancel assignmentId={assignmentId} />
    </div>
  </div>;
}

export function HandinCapturePage() {
  const { id = '' } = useParams();
  const [search] = useSearchParams();
  const draft = search.get('draft');
  const handin = useHandin(draft);
  if (draft && handin.isPending) return <LoadingState message="Opening camera…" />;
  const view = handin.data;
  if (view?.assignment_id === id && view.method === 'photo' && view.status === 'capturing') {
    return <Capture key={view.handin_id} handin={view} />;
  }
  return <div className="grid justify-items-start gap-3">
    <ErrorNotice tone="info">Photo capture is closed.</ErrorNotice>
    <Link to={`/assignments/${id}/handin${draft ? `?draft=${encodeURIComponent(draft)}` : ''}`}
      className={buttonClasses({ variant: 'secondary', touch: true })}>Back to hand-in</Link>
  </div>;
}
