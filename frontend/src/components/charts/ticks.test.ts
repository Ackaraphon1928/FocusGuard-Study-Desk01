import { describe, expect, it } from 'vitest';
import { barTicks } from './ticks';

describe('barTicks', () => {
  it('uses even steps that cover the largest value', () => {
    expect(barTicks(4.4)).toEqual([0, 2, 4, 6]);
    expect(barTicks(0.3)).toEqual([0, 0.5, 1]);
    expect(barTicks(60)).toEqual([0, 20, 40, 60]);
    expect(barTicks(0)).toEqual([0, 0.5, 1]);
    expect(barTicks(0.3, 1)).toEqual([0, 1]);
    expect(barTicks(2.6, 1)).toEqual([0, 1, 2, 3]);
  });
});
