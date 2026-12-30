import { useCallback, useEffect, useState } from 'react'
import { Alert, Badge, Button, Card, Field, PageHeader, inputClass } from '../components/ui'
import { api } from '../api/client'
import type { Integration } from '../types'

interface AiStatus {
  server_provider: string
  server_configured: boolean
  user_provider: string
  user_configured: boolean
  effective_configured: boolean
  fallback_mode: string
}

export function IntegrationsPage() {
  const [integrations, setIntegrations] = useState<Integration[]>([])
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null)
  const [smtp, setSmtp] = useState({
    email_address: '', app_password: '', smtp_host: 'smtp.gmail.com', smtp_port: 587, smtp_mode: 'starttls',
  })
  const [verifySmtp, setVerifySmtp] = useState(true)
  const [ai, setAi] = useState({ provider: 'none', api_key: '', model: '' })
  const [oauthState, setOauthState] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => Promise.all([
    api.get<Integration[]>('/api/integrations'),
    api.get<AiStatus>('/api/integrations/ai'),
  ]).then(([rows, status]) => { setIntegrations(rows); setAiStatus(status) }).catch((e) => setError(e.message)), [])
  useEffect(() => { load() }, [load])

  const completeGmail = useCallback(async (state: string) => {
    setError('')
    setMessage('')
    setBusy(true)
    try {
      await api.post('/api/integrations/gmail/complete', { state })
      setOauthState('')
      setMessage('Gmail OAuth connected.')
      await load()
    } catch (err: any) { setError(err.message) } finally { setBusy(false) }
  }, [load])

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.data && event.data.type === 'gmail_oauth_connected' && oauthState) {
        completeGmail(oauthState)
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [oauthState, completeGmail])

  const startGmail = async () => {
    setError('')
    setMessage('')
    try {
      const res = await api.get<{ authorization_url: string; state: string }>('/api/integrations/gmail/start')
      setOauthState(res.state)
      window.open(res.authorization_url, 'gmail_oauth', 'width=520,height=680')
      setMessage('Complete Google authorization in the popup, then click "Finish Gmail connection" if it does not close automatically.')
    } catch (err: any) { setError(err.message) }
  }

  const disconnectGmail = async () => {
    try {
      await api.post('/api/integrations/gmail/disconnect')
      setMessage('Gmail disconnected and token revoked.')
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const connectSmtp = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setMessage('')
    setBusy(true)
    try {
      await api.post(`/api/integrations/smtp?verify=${verifySmtp}`, smtp)
      setSmtp((s) => ({ ...s, app_password: '' }))
      setMessage('SMTP account connected.')
      await load()
    } catch (err: any) { setError(err.message) } finally { setBusy(false) }
  }

  const disconnectSmtp = async () => {
    try {
      await api.delete('/api/integrations/smtp')
      setMessage('SMTP disconnected.')
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const saveAi = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setMessage('')
    try {
      await api.put('/api/integrations/ai', ai)
      setAi((a) => ({ ...a, api_key: '' }))
      setMessage('AI provider settings saved. If no provider is configured, conservative template personalization is used.')
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const byProvider = (p: string) => integrations.find((i) => i.provider === p)

  return (
    <div>
      <PageHeader
        title="Your account & integrations"
        description="Connect the inbox you want to send from. Credentials are encrypted per user and never shared across accounts."
      />
      {error && <div className="mb-4"><Alert>{error}</Alert></div>}
      {message && <div className="mb-4"><Alert type="success">{message}</Alert></div>}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="mb-1 text-lg font-semibold">Gmail OAuth 2.0</h2>
          <p className="mb-4 text-xs text-slate-500">
            Requires GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in your server environment and the redirect URI registered in Google Cloud.
          </p>
          {byProvider('gmail_oauth') ? (
            <div className="rounded-lg bg-slate-50 p-4">
              <div className="flex items-center gap-2"><Badge value={byProvider('gmail_oauth')!.status} /><span className="text-sm font-medium">{byProvider('gmail_oauth')!.email_address}</span></div>
              {byProvider('gmail_oauth')!.last_error && <p className="mt-2 text-xs text-rose-700">{byProvider('gmail_oauth')!.last_error}</p>}
              <div className="mt-3"><Button variant="danger" onClick={disconnectGmail}>Disconnect & revoke</Button></div>
            </div>
          ) : (
            <div className="space-y-3">
              <Button onClick={startGmail} disabled={busy}>Connect Gmail</Button>
              {oauthState && <div><Button variant="secondary" disabled={busy} onClick={() => completeGmail(oauthState)}>Finish Gmail connection</Button></div>}
            </div>
          )}
        </Card>

        <Card>
          <h2 className="mb-1 text-lg font-semibold">SMTP / App Password</h2>
          <p className="mb-4 text-xs text-slate-500">
            Works with Gmail App Passwords or any SMTP provider. Stored encrypted and used only to send your own approved emails.
          </p>
          {byProvider('smtp') && (
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 p-3 text-sm">
              <span><Badge value="connected" /> {byProvider('smtp')!.email_address} ({byProvider('smtp')!.smtp_host}:{byProvider('smtp')!.smtp_port})</span>
              <Button variant="ghost" onClick={disconnectSmtp}>Disconnect</Button>
            </div>
          )}
          <form onSubmit={connectSmtp} className="grid gap-3 sm:grid-cols-2">
            <Field label="Sending email *"><input className={inputClass} type="email" required value={smtp.email_address} onChange={(e) => setSmtp({ ...smtp, email_address: e.target.value })} /></Field>
            <Field label="App password *" hint="Not your regular account password"><input className={inputClass} type="password" required value={smtp.app_password} onChange={(e) => setSmtp({ ...smtp, app_password: e.target.value })} /></Field>
            <Field label="SMTP host"><input className={inputClass} value={smtp.smtp_host} onChange={(e) => setSmtp({ ...smtp, smtp_host: e.target.value })} /></Field>
            <Field label="Port"><input className={inputClass} type="number" min={1} max={65535} value={smtp.smtp_port} onChange={(e) => setSmtp({ ...smtp, smtp_port: Number(e.target.value) })} /></Field>
            <Field label="Security mode">
              <select className={inputClass} value={smtp.smtp_mode} onChange={(e) => setSmtp({ ...smtp, smtp_mode: e.target.value })}>
                <option value="starttls">STARTTLS (587)</option>
                <option value="ssl">SSL/TLS (465)</option>
              </select>
            </Field>
            <label className="flex items-center gap-2 self-end pb-2 text-sm text-slate-700">
              <input type="checkbox" checked={verifySmtp} onChange={(e) => setVerifySmtp(e.target.checked)} /> Verify credentials now
            </label>
            <div className="sm:col-span-2"><Button type="submit" disabled={busy}>{busy ? 'Connecting...' : 'Save SMTP account'}</Button></div>
          </form>
        </Card>
      </div>

      <Card className="mt-6">
        <h2 className="mb-1 text-lg font-semibold">AI provider (optional)</h2>
        <p className="mb-4 text-xs text-slate-500">
          {aiStatus?.fallback_mode || 'Without an AI key, the platform uses conservative, grounded template personalization.'}
          {' '}Server default: {aiStatus?.server_provider || 'none'}
          {aiStatus?.user_configured ? ` · Your saved provider: ${aiStatus.user_provider}` : ''}
        </p>
        <form onSubmit={saveAi} className="grid gap-3 md:grid-cols-3">
          <Field label="Provider">
            <select className={inputClass} value={ai.provider} onChange={(e) => setAi({ ...ai, provider: e.target.value })}>
              <option value="none">None — template fallback</option>
              <option value="openai">OpenAI</option>
              <option value="anthropic">Anthropic</option>
            </select>
          </Field>
          <Field label="API key" hint="Leave blank to clear a previously saved key"><input className={inputClass} type="password" value={ai.api_key} onChange={(e) => setAi({ ...ai, api_key: e.target.value })} /></Field>
          <Field label="Model (optional)"><input className={inputClass} value={ai.model} onChange={(e) => setAi({ ...ai, model: e.target.value })} placeholder="provider default" /></Field>
          <div className="md:col-span-3"><Button type="submit">Save AI settings</Button></div>
        </form>
      </Card>
    </div>
  )
}
