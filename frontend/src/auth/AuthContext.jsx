import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { api, setUnauthorizedHandler, tokenStore } from '../api/client'

const AuthContext = createContext(null)

// status: 'loading' (checking a saved token) | 'authenticated' | 'anonymous' | 'unreachable'
export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [status, setStatus] = useState(tokenStore.get() ? 'loading' : 'anonymous')
  const [notice, setNotice] = useState('')

  const logout = useCallback((message = '') => {
    tokenStore.clear()
    setUser(null)
    setStatus('anonymous')
    setNotice(message)
  }, [])

  // Any API call that gets a 401 signs the user out with a clear message.
  useEffect(() => {
    setUnauthorizedHandler(() => logout('Your session has expired. Please sign in again.'))
  }, [logout])

  // Persistent login: validate the saved token by asking the backend who we are.
  const validateToken = useCallback(async () => {
    try {
      setUser(await api.get('/auth/me'))
      setStatus('authenticated')
    } catch (err) {
      if (err.status === 0) {
        setStatus('unreachable') // backend is down: keep the token, offer a retry
      } else {
        tokenStore.clear()
        setStatus('anonymous')
      }
    }
  }, [])

  // On first load, `status` already starts as 'loading' when a token is saved.
  useEffect(() => {
    // State is only set after the network call returns, so this is not a cascading render.
    // oxlint-disable-next-line react/set-state-in-effect
    if (tokenStore.get()) validateToken()
  }, [validateToken])

  const retry = useCallback(() => {
    setStatus('loading')
    validateToken()
  }, [validateToken])

  // If the user signs out in another tab, sign out here too.
  useEffect(() => {
    const onStorage = (event) => {
      if (event.key === tokenStore.key && !event.newValue) {
        logout('You were signed out in another tab.')
      }
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [logout])

  const login = useCallback(async (email, password) => {
    const { access_token } = await api.login(email, password)
    tokenStore.set(access_token)
    setUser(await api.get('/auth/me'))
    setNotice('')
    setStatus('authenticated')
  }, [])

  const register = useCallback(
    async (fields) => {
      await api.post('/auth/register', fields)
      await login(fields.email, fields.password)
    },
    [login],
  )

  const value = useMemo(
    () => ({ user, status, notice, login, register, logout, retry }),
    [user, status, notice, login, register, logout, retry],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>')
  return ctx
}
