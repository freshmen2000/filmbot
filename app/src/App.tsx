import { useEffect } from 'react'
import { useAuth } from './auth'
import { NavProvider, useNav, type Page, type Tab } from './nav'
import Frames from './screens/Frames'
import Home from './screens/Home'
import Library from './screens/Library'
import Login from './screens/Login'
import Mood from './screens/Mood'
import Movie from './screens/Movie'
import Person from './screens/Person'
import Profile from './screens/Profile'
import Quiz from './screens/Quiz'
import Match from './screens/Match'
import Recap, { recapYear } from './screens/Recap'
import Results from './screens/Results'
import Search from './screens/Search'
import { initNotifications } from './notify'
import { t } from './i18n'

const TABS: { key: Tab; icon: string; label: string }[] = [
  { key: 'home', icon: '🏠', label: 'Главная' },
  { key: 'search', icon: '🔎', label: 'Поиск' },
  { key: 'quiz', icon: '🧠', label: 'Квиз' },
  { key: 'library', icon: '🎬', label: 'Мои' },
  { key: 'profile', icon: '🐈', label: 'Профиль' },
]

function PageView({ page }: { page: Page }) {
  switch (page.kind) {
    case 'movie':
      return <Movie id={page.id} />
    case 'person':
      return <Person id={page.id} />
    case 'mood':
      return <Mood />
    case 'frames':
      return <Frames />
    case 'match':
      return <Match />
    case 'recap':
      return <Recap year={page.year} />
    case 'results':
      return <Results title={page.title} summary={page.summary} items={page.items} cursor={page.cursor} />
  }
}

function Shell() {
  const { state } = useAuth()
  const { tab, setTab, stack, push } = useNav()

  // Уведомления: разрешение при первом запуске, расписание на ближайшие дни, переход по нажатию.
  useEffect(() => {
    void initNotifications((extra) => {
      if (extra.movie_id) push({ kind: 'movie', id: extra.movie_id })
      else if (extra.kind === 'quiz') setTab('quiz')
      else if (extra.kind === 'recap') push({ kind: 'recap', year: recapYear() })
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  if (state.status !== 'in') return null

  return (
    <>
      {/* Вкладки не размонтируются, пока открыта страница поверх, — результаты поиска и квиз не теряются. */}
      <div className="layer" style={{ display: stack.length ? 'none' : 'block' }}>
        <div style={{ display: tab === 'home' ? 'block' : 'none' }}><Home /></div>
        <div style={{ display: tab === 'search' ? 'block' : 'none' }}><Search /></div>
        <div style={{ display: tab === 'quiz' ? 'block' : 'none' }}><Quiz /></div>
        {tab === 'library' && <Library />}
        {tab === 'profile' && <Profile me={state.me} />}
      </div>
      {stack.map((p, i) => (
        <div key={i} className="layer page" style={{ display: i === stack.length - 1 ? 'block' : 'none' }}>
          <PageView page={p} />
        </div>
      ))}
      {!stack.length && (
        <nav className="tabbar">
          {TABS.map((tb) => (
            <button key={tb.key} className={tb.key === tab ? 'on' : ''} onClick={() => setTab(tb.key)}>
              <span>{tb.icon}</span>
              {t(tb.label)}
            </button>
          ))}
        </nav>
      )}
    </>
  )
}

export default function App() {
  const { state } = useAuth()
  if (state.status === 'loading') {
    return (
      <main className="screen center">
        <img className="splash" src="/icon-192.png" alt="" />
        <div className="spinner" />
      </main>
    )
  }
  if (state.status === 'out') return <Login />
  return (
    <NavProvider>
      <Shell />
    </NavProvider>
  )
}
