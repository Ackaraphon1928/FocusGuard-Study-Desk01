import { visionCalibrate, visionInput, visionPreview, visionStart, visionStatus, visionStop, visionView } from '../client';
import type { VisionInputRequest, VisionStartRequest, VisionViewRequest } from '../client/types.gen';

export async function getVisionStatus(signal?: AbortSignal) {
  return (await visionStatus({ signal, throwOnError: true })).data;
}

export async function setVisionInput(body: VisionInputRequest, keepalive = false) {
  return (await visionInput({ body, keepalive, throwOnError: true })).data;
}

export async function startVision(body: VisionStartRequest) {
  return (await visionStart({ body, throwOnError: true })).data;
}

export async function stopVision(keepalive = false) {
  return (await visionStop({ body: {}, keepalive, throwOnError: true })).data;
}

export async function calibrateVision() {
  return (await visionCalibrate({ body: {}, throwOnError: true })).data;
}

export async function setVisionView(view: VisionViewRequest['view']) {
  return (await visionView({ body: { view }, throwOnError: true })).data;
}

export async function setVisionPreview(enabled: boolean, keepalive = false) {
  return (await visionPreview({ body: { enabled }, keepalive, throwOnError: true })).data;
}
