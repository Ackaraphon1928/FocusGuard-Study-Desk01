/**
 * True in a development build (`vite dev`), false in a release build.
 * Simulation tools (demo lab, PC camera lab, mode switches, diagnostics) are gated on this.
 * It is a function so tests can mock it: `vi.mock('../lib/env', () => ({ isDevBuild: () => false }))`.
 */
export function isDevBuild(): boolean {
  return import.meta.env.DEV;
}
