import { control, demo, modeChange, summary, visionSource } from '../client';
import type { ControlAction, DataMode, Scenario } from './types';

export async function sendControl(action: ControlAction) {
  return (await control({ body: { action }, throwOnError: true })).data;
}

export async function setScenario(scenario: Scenario) {
  return (await demo({ body: { scenario }, throwOnError: true })).data;
}

export async function setMode(mode: DataMode) {
  return (await modeChange({ body: { mode }, throwOnError: true })).data;
}

export async function setVisionSource(source: 'simulated' | 'pc_camera') {
  return (await visionSource({ body: { source }, throwOnError: true })).data;
}

export async function writeSessionSummary(sessionId: string) {
  return (await summary({ path: { session_id: sessionId }, throwOnError: true })).data;
}
