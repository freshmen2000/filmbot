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
import Results from './screens/Results'
import Search from './screens/Search'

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
    case 'results':
      return <Results title={page.title} summary={page.summary} items={page.items} cursor={page.cursor} />
  }
}

function Shell() {
  const { state } = useAuth()
  const { tab, setTab, stack } = useNav()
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
          {TABS.map((t) => (
            <button key={t.key} className={t.key === tab ? 'on' : ''} onClick={() => setTab(t.key)}>
              <span>{t.icon}</span>
              {t.label}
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
