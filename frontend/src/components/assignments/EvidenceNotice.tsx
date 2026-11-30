import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Camera } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';
import type { EvidenceView } from '../../client';
import { disputeEvidenceMutation, listEvidenceQueryKey } from '../../client/@tanstack/react-query.gen';
import { ApiError } from '../../lib/api';
import { useEvidencePhotos } from '../../lib/queries';
import { notifyError } from '../../lib/toast';
import { Badge, Button, Modal } from '../console';

const labels: Record<string, string> = {
  PHONE_IN_USE: 'phone in use',
  HEAD_DOWN: 'head down',
  OTHER: 'off-task activity',
  POSTURE_WARNING: 'posture warning',
  LEAN_WARNING: 'leaning warning',
};
const localImage = (photo: EvidenceView) => `/api/evidence/${encodeURIComponent(photo.evidence_id)}/image`;
const clock = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Bangkok', hour: '2-digit', minute: '2-digit' });

function DisputeDialog({ photo, onClose }: { photo: EvidenceView; onClose: () => void }) {
  const [note, setNote] = useState('');
  const client = useQueryClient();
  const dispute = useMutation({
    ...disputeEvidenceMutation(),
    onError: error => notifyError(error instanceof ApiError ? error.message : "Couldn't save the dispute. Try again."),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: listEvidenceQueryKey() });
      onClose();
    },
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    dispute.mutate({ path: { evidence_id: photo.evidence_id }, body: { note: note.trim() } });
  }
  return <Modal open title="Dispute this photo" onClose={onClose} description="Your guardian will see your note with the photo.">
    <form onSubmit={submit} className="grid gap-4">
      <label className="grid gap-2 text-sm font-semibold">Note
        <textarea rows={3} value={note} maxLength={140} onChange={event => setNote(event.target.value)}
          className="w-full rounded-lg border border-line bg-surface p-3 text-ink" />
      </label>
      <div className="flex flex-wrap justify-end gap-2">
        <Button type="button" variant="secondary" touch onClick={onClose}>Cancel</Button>
        <Button type="submit" touch disabled={dispute.isPending}>Send dispute</Button>
      </div>
    </form>
  </Modal>;
}

export function EvidenceNotice({ enabled }: { enabled: boolean }) {
  const evidence = useEvidencePhotos(enabled);
  const [now, setNow] = useState(() => Date.now());
  const [chosen, setChosen] = useState<EvidenceView | null>(null);
  const [dismissed, setDismissed] = useState<string | null>(null);
  useEffect(() => {
    if (!enabled) return;
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, [enabled]);
  const photo = enabled ? evidence.data?.find(item => !item.uploaded && !item.disputed
    && item.evidence_id !== dismissed && now - Date.parse(item.at) < 8000) : undefined;
  return <>
    {photo && !chosen && <aside aria-label="Evidence photo" className="fixed inset-x-3 bottom-[calc(var(--tabbar-h)+.75rem)] z-40 mx-auto max-w-md rounded-xl border border-line bg-surface p-4 shadow-dialog sm:inset-x-auto sm:right-5 sm:bottom-5">
      <div className="flex items-center gap-3">
        <img src={localImage(photo)} alt="Evidence photo" className="size-16 rounded-lg bg-neutral-bg object-cover" />
        <div className="grid min-w-0 gap-1">
          <p role="status" className="m-0 text-sm font-semibold">Photo saved for your guardian: {labels[photo.label] ?? photo.label}</p>
          <Button variant="ghost" className="justify-self-start" onClick={() => setChosen(photo)}>That's not right</Button>
        </div>
      </div>
    </aside>}
    {chosen && <DisputeDialog key={chosen.evidence_id} photo={chosen} onClose={() => {
      setDismissed(chosen.evidence_id);
      setChosen(null);
    }} />}
  </>;
}

export function EvidencePhotoList({ photos }: { photos: EvidenceView[] }) {
  const [chosen, setChosen] = useState<EvidenceView | null>(null);
  return <>
    <ul className="m-0 list-none divide-y divide-line p-0">
      {photos.map(photo => <li key={photo.evidence_id} className="flex flex-wrap items-center gap-3 py-3">
        {photo.uploaded
          ? <Camera aria-hidden className="size-5 shrink-0 text-muted-strong" />
          : <a href={localImage(photo)} target="_blank" rel="noreferrer">
            <img src={localImage(photo)} alt="View evidence photo" className="size-14 rounded-md bg-neutral-bg object-cover" />
          </a>}
        <div className="min-w-0 flex-1">
          <p className="m-0 text-sm font-semibold capitalize">{labels[photo.label] ?? photo.label}</p>
          <p className="m-0 text-xs text-muted-strong">{clock.format(new Date(photo.at))}</p>
          {photo.disputed && <p className="m-0 break-words text-xs text-muted-strong">Disputed{photo.dispute_note ? `: ${photo.dispute_note}` : ''}</p>}
        </div>
        {photo.uploaded && <Badge tone="muted">Uploaded</Badge>}
        {!photo.disputed && <Button variant="secondary" touch onClick={() => setChosen(photo)}>That's not right</Button>}
      </li>)}
    </ul>
    {chosen && <DisputeDialog key={chosen.evidence_id} photo={chosen} onClose={() => setChosen(null)} />}
  </>;
}
