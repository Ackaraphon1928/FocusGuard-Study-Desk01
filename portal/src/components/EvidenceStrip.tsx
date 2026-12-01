import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Camera } from 'lucide-react';
import { useState } from 'react';
import type { EvidencePhotoView } from '../client';
import { deleteEvidenceMutation, getReportQueryKey } from '../client/@tanstack/react-query.gen';
import { toToast } from '../lib/api';
import { formatClock } from '../lib/time';
import { notify } from '../lib/toast';
import { ConfirmDialog } from './ConfirmDialog';
import { Button, Card, Modal } from './ui';

const labels: Record<string, string> = {
  PHONE_IN_USE: 'Phone in use',
  HEAD_DOWN: 'Head down',
  OTHER: 'Off-task activity',
  POSTURE_WARNING: 'Posture warning',
  LEAN_WARNING: 'Leaning warning',
};

export function EvidenceStrip({ photos, timezone }: { photos: EvidencePhotoView[]; timezone: string }) {
  const [photoId, setPhotoId] = useState<string | null>(null);
  const [deleteId, setDeleteId] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const selected = photos.find(photo => photo.evidence_id === photoId);
  const deletion = useMutation({
    ...deleteEvidenceMutation(),
    onError: error => toToast(error),
    onSuccess: (_data, request) => {
      const photo = photos.find(item => item.evidence_id === request.path.evidenceId);
      setDeleteId(null);
      setPhotoId(null);
      notify({ message: 'Photo deleted.', tone: 'info' });
      if (photo) void queryClient.invalidateQueries({
        queryKey: getReportQueryKey({ path: { assignmentId: photo.assignment_id } }),
      });
    },
  });
  if (photos.length === 0) return null;

  return <section aria-label="Evidence photos">
    <Card className="grid gap-1 p-4 sm:p-5">
      <h2 className="m-0 text-base font-semibold">Evidence photos</h2>
      <ul className="m-0 list-none p-0">
        {photos.map(photo => <li key={photo.evidence_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line py-2.5 last:border-b-0">
          <time dateTime={photo.at} className="type-time w-12 shrink-0 text-muted-strong">{formatClock(photo.at, timezone)}</time>
          <div className="min-w-0 flex-1">
            <p className="m-0 text-sm">{labels[photo.label] ?? photo.label}</p>
            {photo.disputed && <p className="m-0 break-words text-xs text-warning-ink-strong">
              {photo.dispute_note ? `Disputed: ${photo.dispute_note}` : 'Disputed'}
            </p>}
          </div>
          <Button variant="ghost" onClick={() => setPhotoId(photo.evidence_id)} aria-label={`View photo at ${formatClock(photo.at, timezone)}`}>
            <Camera aria-hidden className="size-4" /> View
          </Button>
        </li>)}
      </ul>
      <Modal open={Boolean(selected)} title="Evidence photo" onClose={() => setPhotoId(null)}>
        {selected?.url
          ? <img src={selected.url} alt={labels[selected.label] ?? selected.label} referrerPolicy="no-referrer" className="w-full rounded-lg border border-line" />
          : <p className="text-sm text-muted-strong">This photo is unavailable.</p>}
        {selected?.disputed && <p className="text-sm text-warning-ink-strong">
          {selected.dispute_note ? `Disputed: ${selected.dispute_note}` : 'Disputed'}
        </p>}
        {selected && <Button variant="danger" className="mt-4" onClick={() => {
          setDeleteId(selected.evidence_id);
          setPhotoId(null);
        }}>Delete photo</Button>}
      </Modal>
      <ConfirmDialog open={deleteId !== null} title="Delete this photo?"
        description="It will be removed from this report." confirmLabel="Delete photo"
        busy={deletion.isPending} onClose={() => setDeleteId(null)}
        onConfirm={() => { if (deleteId) deletion.mutate({ path: { evidenceId: deleteId } }); }} />
    </Card>
  </section>;
}
