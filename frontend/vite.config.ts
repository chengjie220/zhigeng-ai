/// <reference types="vitest" />
import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: 5173,
    // 后端联调时把 VITE_USE_MOCK 设为 false，请求会经代理转发到 FastAPI
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    include: ['tests/**/*.spec.ts'],
    reporters: ['default'],
  },
  build: {
    rollupOptions: {
      output: {
        // 农历库只服务日历页，单独成块，别拖累首屏
        manualChunks: {
          lunar: ['lunar-javascript'],
        },
      },
    },
  },
})
