import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  appId: 'ru.kinokot.app',
  appName: 'КиноКот',
  webDir: 'dist',
  server: {
    androidScheme: 'https',
    // Пока API доступно по http в домашней сети. Когда появится домен с HTTPS — убрать.
    cleartext: true,
  },
  plugins: {
    // Запросы идут через нативный HTTP Android: нет CORS и блокировки http из https-страницы.
    CapacitorHttp: { enabled: true },
  },
}

export default config
