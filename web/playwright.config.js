import { defineConfig } from '@playwright/test'

const port = Number(process.env.TW_TEST_WEB_PORT ?? 4173)
if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('Invalid preview port')
const baseURL = 'http://127.0.0.1:' + port

export default defineConfig({
  testDir: 'tests',
  workers: 1,
  use: { baseURL },
  webServer: {
    command: 'node locked-tool/run.mjs preview --host 127.0.0.1 --port ' + port + ' --strictPort',
    url: baseURL + '/api/csrf',
    timeout: 60000,
  },
})
