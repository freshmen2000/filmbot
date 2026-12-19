import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  appId: 'ru.kinokot.app',
  appName: 'КиноКот',
  webDir: 'dist',
  server: {
    // Пока API работает по http (домашняя сеть), страница приложения тоже http — иначе WebView блокирует картинки
    // с http-адреса. Когда появится домен с HTTPS: androidScheme 'https', cleartext и allowMixedContent убрать.
    androidScheme: 'http',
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
