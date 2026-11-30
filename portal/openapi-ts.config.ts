import { defineConfig } from '@hey-api/openapi-ts';

export default defineConfig({
  input: '../cloud/openapi/portal.json',
  output: 'src/client',
  plugins: [
    { name: '@hey-api/client-fetch', baseUrl: false },
    '@hey-api/typescript',
    '@hey-api/sdk',
    '@tanstack/react-query',
  ],
});
