import { describe, expect, it } from 'vitest';
import { historyMetrics, recordedScore } from './studyConditions';
import { historyFixture } from '../test/fixtures';

describe('studyConditions', () => {
  it('registers accel_dyn_g in historyMetrics', () => {
    expect(historyMetrics).toContainEqual({
      key: 'accel_dyn_g',
      label: 'Dynamic acceleration',
      unit: 'g',
      color: '#3b8270',
      digits: 3,
    });
  });

  it('scores occupied and camera-fallback points while excluding empty or unknown occupancy', () => {
    const base = historyFixture[0]!;
    expect(recordedScore({ ...base, occupancy_input: 1, occupied: true, score: 91 })).toBe(91);
    expect(recordedScore({ ...base, occupancy_input: null, occupied: true, score: 88 })).toBe(88);
    expect(recordedScore({ ...base, occupancy_input: 0, occupied: true, score: 95 })).toBeNull();
    expect(recordedScore({ ...base, occupancy_input: null, occupied: false, score: 95 })).toBeNull();
  });
});
