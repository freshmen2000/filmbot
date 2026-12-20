import { useCallback, useEffect, useRef, useState } from 'react'
import { App } from '@capacitor/app'
import { AppLauncher } from '@capacitor/app-launcher'
import { Browser } from '@capacitor/browser'
import { Capacitor } from '@capacitor/core'
import { api, errorText, type FlowStart, type Provider, type Tokens } from './api'
import { t } from './i18n'

export interface Waiting {
  provider: Provider
  code: string | null
  expiresAt: number
  url?: string
}

/** Открыть ссылку входа: Telegram — сразу в приложении Telegram, Яндекс/VK — во встроенной вкладке браузера. */
async function openLogin(provider: Provider, url: string) {
  if (Capacitor.getPlatform() === 'web') {
    window.open(url, '_blank', 'noopener')
    return
  }
  if (provider === 'telegram') {
    const m = url.match(/^https:\/\/t\.me\/([^?]+)\?start=(.+)$/)
    if (m) {
      try {
        const { completed } = await AppLauncher.openUrl({ url: `tg://resolve?domain=${m[1]}&start=${m[2]}` })
        if (completed) return
      } catch {
        /* Telegram не установлен — откроем t.me в браузере */
      }
    }
  }
  await Browser.open({ url })
}

/**
 * Поток входа: start() создаёт поток на сервере и открывает ссылку, дальше опрос раз в 2 с
 * (и сразу при возврате в приложение). onDone получает токены.
 */
export function useLoginFlow(onDone: (t: Tokens, switched: boolean) => Promise<void>) {
  const [waiting, setWaiting] = useState<Waiting | null>(null)
  const [error, setError] = useState<string | null>(null)
  const flowRef = useRef<FlowStart | null>(null)
  const busy = useRef(false)

  const stop = useCallback(() => {
    flowRef.current = null
    setWaiting(null)
  }, [])

  const poll = useCallback(async () => {
    const flow = flowRef.current
    if (!flow || busy.current) return
    busy.current = true
    try {
      const res = await api.pollFlow(flow.flow_id)
      if (flowRef.current !== flow) return
      if (res.status === 'pending') return
      stop()
      if (Capacitor.getPlatform() !== 'web') Browser.close().catch(() => undefined)
      if (res.status === 'done') await onDone(res.tokens, res.switched_account)
      else if (res.status === 'expired') setError(t('Время на вход истекло. Попробуйте ещё раз.'))
      else setError(errorText(res.error || res.status))
    } catch (e) {
      // Временный сбой сети — продолжаем опрос, пока поток не истечёт.
      if (Date.now() > (waiting?.expiresAt ?? 0)) {
        stop()
        setError(errorText(e))
      }
    } finally {
      busy.current = false
    }
  }, [onDone, stop, waiting])

  useEffect(() => {
    if (!waiting) return
    const timer = setInterval(poll, 2000)
    const sub = App.addListener('resume', () => void poll())
    return () => {
      clearInterval(timer)
      void sub.then((s) => s.remove())
    }
  }, [waiting, poll])

  const start = useCallback(async (provider: Provider, link = false) => {
    setError(null)
    try {
      const flow = await api.startFlow(provider, link)
      flowRef.current = flow
      setWaiting({ provider, code: flow.confirm_code, expiresAt: Date.now() + flow.expires_in * 1000, url: flow.open_url })
      await openLogin(provider, flow.open_url)
    } catch (e) {
      stop()
      setError(errorText(e))
    }
  }, [stop])

  return { waiting, error, start, cancel: stop, setError }
}
