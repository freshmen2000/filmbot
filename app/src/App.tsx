import { useAuth } from './auth'
import Login from './screens/Login'
import Profile from './screens/Profile'

export default function App() {
  const { state } = useAuth()
  if (state.status === 'loading') {
    return (
      <main className="screen center">
        <div className="logo">🐈</div>
        <div className="spinner" />
      </main>
    )
  }
  return state.status === 'in' ? <Profile me={state.me} /> : <Login />
}
