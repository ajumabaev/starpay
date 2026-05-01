import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'path';

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 5173,
    host: true, // обязательно для доступа снаружи контейнера
    strictPort: true,
    watch: {
      usePolling: true,
    },
    proxy: {
      '/api': {
        target: 'http://backend:8000',
        changeOrigin: true,
        ws: true, // proxy WebSocket upgrades too
      },
      '/fragment': {
        target: 'http://backend:8000',
        changeOrigin: true,
      },
      '/ws': {
        target: 'ws://backend:8000',
        changeOrigin: true,
        ws: true,
      },
    },
    allowedHosts: ['localhost', 'aron-radioisotopic-squeakingly.ngrok-free.dev'],
  },
});
