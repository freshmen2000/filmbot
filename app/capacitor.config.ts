import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  appId: 'ru.kinokot.app',
  appName: 'КиноКот',
  webDir: 'dist',
  server: {
    // API работает по HTTPS (кинокот.рф), поэтому и страница приложения — https, без исключений для http.
    androidScheme: 'https',
  },
  plugins: {
    // Запросы идут через нативный HTTP Android: нет проблем с CORS.
    CapacitorHttp: { enabled: true },
  },
}

export default config
