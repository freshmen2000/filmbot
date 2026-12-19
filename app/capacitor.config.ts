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
    // Локальные уведомления (раз в 2–3 дня): белый значок-кот и фирменный оранжевый.
    LocalNotifications: { smallIcon: 'ic_stat_kinokot', iconColor: '#FFB347' },
  },
}

export default config
