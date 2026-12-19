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
  android: {
    // Картинки грузятся с http://192.168.0.128:8090 в https-странице приложения. С доменом на HTTPS — убрать.
    allowMixedContent: true,
  },
  plugins: {
    // Запросы идут через нативный HTTP Android: нет CORS и блокировки http из https-страницы.
    CapacitorHttp: { enabled: true },
  },
}

export default config
