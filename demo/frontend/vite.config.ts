import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import path from 'path';
import {defineConfig} from 'vite';

const API_PORT = process.env.AKITA_PORT || '5002'; // backend port; `make dev` sets it
const NETWORK_MESSAGE = `Cannot reach the AKITA server. Is it running on port ${API_PORT}?`;

export default defineConfig(() => {
  return {
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, '.'),
      },
    },
    server: {
      // http-proxy pipes the body, so NDJSON streams
      proxy: {
        '/api': {
          target: `http://127.0.0.1:${API_PORT}`,
          changeOrigin: true,
          // Backend down: 502 with an AKITA error body
          configure: (proxy) => {
            proxy.on('error', (_err, _req, res) => {
              if (!('req' in res) || res.headersSent || res.writableEnded) return;
              res.writeHead(502, { 'Content-Type': 'application/json' });
              res.end(JSON.stringify({ detail: { code: 'NETWORK', message: NETWORK_MESSAGE } }));
            });
          },
        },
      },
    },
  };
});
