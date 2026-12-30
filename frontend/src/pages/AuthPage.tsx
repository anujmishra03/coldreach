import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Card, Field, inputClass } from '../components/ui'
import { useAuth } from '../context/AuthContext'

export function AuthPage({ mode }: { mode: 'login' | 'register' }) {
  const { login, register } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [fullName, setFullName] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      if (mode === 'register') await register(email, fullName, password)
      else await login(email, password)
      navigate('/dashboard')
    } catch (err: any) {
      setError(err.message || 'Authentication failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4 py-12">
      <Card className="w-full max-w-md">
        <div className="mb-6 text-center">
          <h1 className="text-2xl font-bold">{mode === 'register' ? 'Create your account' : 'Welcome back'}</h1>
          <p className="mt-1 text-sm text-slate-600">
            {mode === 'register' ? 'Your data stays isolated to your own workspace.' : 'Sign in to continue your outreach.'}
          </p>
        </div>
        {error && <div className="mb-4"><Alert>{error}</Alert></div>}
        <form onSubmit={submit} className="space-y-4">
          {mode === 'register' && (
            <Field label="Full name">
              <input className={inputClass} value={fullName} onChange={(e) => setFullName(e.target.value)} required placeholder="Jane Doe" />
            </Field>
          )}
          <Field label="Email address">
            <input className={inputClass} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required placeholder="you@example.com" />
          </Field>
          <Field label="Password" hint={mode === 'register' ? 'At least 8 characters' : undefined}>
            <input className={inputClass} type="password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={mode === 'register' ? 8 : 1} />
          </Field>
          <Button type="submit" disabled={busy} className="w-full">
            {busy ? 'Please wait...' : mode === 'register' ? 'Create account' : 'Log in'}
          </Button>
        </form>
        <p className="mt-5 text-center text-sm text-slate-600">
          {mode === 'register' ? 'Already have an account? ' : 'New here? '}
          <Link to={mode === 'register' ? '/login' : '/register'} className="font-medium text-brand-600 hover:underline">
            {mode === 'register' ? 'Log in' : 'Sign up'}
          </Link>
        </p>
      </Card>
    </div>
  )
}
