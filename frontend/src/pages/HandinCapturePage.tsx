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
import { useHandin } from '../lib/queries';
import { notifyError } from '../lib/toast';
import { HandinCancel } from './HandinPage';

// A preview is refused (422) while a face is in view and unavailable (503) while the camera warms up.
// Both pass, so only a missing or closed capture (404, 409) ends the polling.
const previewEnded = (error: unknown) => error instanceof ApiError && (error.status === 404 || error.status === 409);

function LivePreview() {
  const image = useRef<HTMLImageElement>(null);
  const preview = useQuery({
    ...getHandinPreviewOptions({ parseAs: 'blob' }),
    retry: false,
    gcTime: 0,
    refetchInterval: query => previewEnded(query.state.error) ? false : 500,
  });
  // A failed refresh keeps the last good frame in the query; never show it as if it were live.
  const frame = preview.isError ? undefined : preview.data;
  useEffect(() => {
    if (!frame || !image.current || !URL.createObjectURL) return;
    const url = URL.createObjectURL(frame);
    image.current.src = url;
    return () => URL.revokeObjectURL(url);
  }, [frame]);
  const hint = preview.error instanceof ApiError && preview.error.status === 422
    ? `Move the page into the frame. ${preview.error.message}`
    : 'Waiting for the camera preview…';
  return <div className="grid place-items-center overflow-hidden rounded-xl border border-line bg-neutral-bg">
    {frame
      ? <img ref={image} alt="Live preview of the desk area" className="h-auto w-full" />
      : <p role="status" className="my-8 text-center text-sm text-muted-strong">{hint}</p>}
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
  const [frameError, setFrameError] = useState<string | null>(null);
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
    setFrameError(null);
    try {
      const captured = await capture.mutateAsync({ path: { handin_id: id } });
      queryClient.setQueryData(key, captured);
      setReview(captured.pages);
    } catch (error) {
      if (error instanceof ApiError && error.status === 422) setFrameError(error.message);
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
      {review !== null ? `Review page ${review}` : canCapture ? `Capture page ${handin.pages + 1}` : 'Review your pages'}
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
    {frameError && <ErrorNotice tone="warning">{frameError}</ErrorNotice>}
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
