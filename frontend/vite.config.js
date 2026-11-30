import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// Em desenvolvimento o Vite encaminha cada serviço para sua própria porta.
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api/pacientes': 'http://localhost:8001',
      '/api/medicos': 'http://localhost:8002',
      '/api/agenda': 'http://localhost:8003',
    },
  },
})
