import { useState } from 'react'
import { api, errorText } from '../api'
import { useNav } from '../nav'
import { ErrorBox, Loading, PageHeader, useLoad } from '../ui'
import { t } from '../i18n'

export default function Mood() {
  const { pop, push } = useNav()
  const qs = useLoad(() => api.moodQuestions())
  const [step, setStep] = useState(0)
  const [answers, setAnswers] = useState<Record<string, string | string[]>>({})
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const questions = qs.data?.questions ?? []
  const q = questions[step]

  const finish = async (final: Record<string, string | string[]>) => {
    setBusy(true)
    setErr(null)
    try {
      const page = await api.mood(final)
      pop()
      push({ kind: 'results', title: t('🎭 Под настроение'), items: page.items, cursor: page.cursor })
    } catch (e) {
      setErr(errorText(e))
      setBusy(false)
    }
  }

  const choose = (value: string) => {
    if (!q) return
    if (q.multi) {
      const cur = (answers[q.key] as string[] | undefined) ?? []
      setAnswers({ ...answers, [q.key]: cur.includes(value) ? cur.filter((x) => x !== value) : [...cur, value] })
      return
    }
    const next = { ...answers, [q.key]: value }
    setAnswers(next)
    if (step + 1 < questions.length) setStep(step + 1)
    else void finish(next)
  }

  return (
    <>
      <PageHeader title={t('Под настроение')} />
      <div className="screen-body">
        {qs.loading && <Loading />}
        {qs.error && <ErrorBox text={qs.error} onRetry={qs.reload} />}
        {busy && <Loading text={t('Собираю подборку…')} />}
        {q && !busy && (
          <section className="card mood">
            <p className="muted">
              {t('Вопрос {n} из {total}', { n: step + 1, total: questions.length })}
            </p>
            <h2>{q.text}</h2>
            <div className="actions">
              {q.options.map((o) => {
                const on = q.multi && ((answers[q.key] as string[] | undefined) ?? []).includes(o.value)
                return (
                  <button key={o.value} className={`btn option ${on ? 'on' : ''}`} onClick={() => choose(o.value)}>
                    {on ? '✓ ' : ''}
                    {o.label}
                  </button>
                )
              })}
              {q.multi && (
                <button className="btn accent" onClick={() => finish(answers)}>
                  {t('Готово — показать фильмы')}
                </button>
              )}
            </div>
            {step > 0 && (
              <button className="link" onClick={() => setStep(step - 1)}>
                {t('← Предыдущий вопрос')}
              </button>
            )}
          </section>
        )}
        {err && <p className="error">{err}</p>}
      </div>
    </>
  )
}
