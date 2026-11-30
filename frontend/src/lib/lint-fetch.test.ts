import { ESLint } from 'eslint';
import { expect, it } from 'vitest';

it('rejects direct fetch calls in application code', async () => {
  const eslint = new ESLint();
  const [result] = await eslint.lintText("fetch('/api/state');", { filePath: 'src/pages/Bad.tsx' });
  expect(result.messages.some(message => message.ruleId === 'no-restricted-syntax')).toBe(true);
}, 15000);
