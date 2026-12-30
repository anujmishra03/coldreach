import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Alert, Badge, Button, Card, Field, PageHeader, inputClass } from '../components/ui'
import { api } from '../api/client'
import type { Campaign, Contact, Draft, Integration, Resume } from '../types'

interface CampaignStats {
  total_contacts: number
  approved: number
  rejected: number
  pending_approval: number
  accepted_by_provider: number
  failed: number
  bounced: number
  replied: number
  pending_send: number
  skipped: number
  status: string
}

const EMPTY_FORM = {
  name: '',
  draft_id: '',
  resume_id: '',
  ai_provider: '',
  ai_model: '',
  tone_override: '',
  daily_send_limit: 20,
  delay_seconds: 30,
  max_retries: 2,
}

export function CampaignsPage() {
  const [campaigns, setCampaigns] = useState<Campaign[]>([])
  const [drafts, setDrafts] = useState<Draft[]>([])
  const [resumes, setResumes] = useState<Resume[]>([])
  const [contacts, setContacts] = useState<Contact[]>([])
  const [integrations, setIntegrations] = useState<Integration[]>([])
  const [selectedContacts, setSelectedContacts] = useState<string[]>([])
  const [form, setForm] = useState(EMPTY_FORM)
  const [stats, setStats] = useState<Record<string, CampaignStats>>({})
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  const load = async () => {
    try {
      const [c, d, r, p, i] = await Promise.all([
        api.get<Campaign[]>('/api/campaigns'),
        api.get<Draft[]>('/api/drafts'),
        api.get<Resume[]>('/api/resumes'),
        api.get<Contact[]>('/api/contacts'),
        api.get<Integration[]>('/api/integrations'),
      ])
      setCampaigns(c); setDrafts(d); setResumes(r); setContacts(p); setIntegrations(i)
      const statsEntries = await Promise.all(c.map((item) =>
        api.get<CampaignStats>(`/api/campaigns/${item.id}/stats`).then((s) => [item.id, s] as const).catch(() => null),
      ))
      setStats(Object.fromEntries(statsEntries.filter((x): x is readonly [string, CampaignStats] => x !== null)))
    } catch (err: any) {
      setError(err.message)
    }
  }
  useEffect(() => { load() }, [])

  const create = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setMessage('')
    setBusy(true)
    try {
      const created = await api.post<Campaign>('/api/campaigns', {
        name: form.name,
        draft_id: form.draft_id || null,
        resume_id: form.resume_id || null,
        contact_ids: selectedContacts,
        ai_provider: form.ai_provider,
        ai_model: form.ai_model,
        tone_override: form.tone_override,
        daily_send_limit: Number(form.daily_send_limit),
        delay_seconds: Number(form.delay_seconds),
        max_retries: Number(form.max_retries),
      })
      setMessage(`Campaign "${created.name}" created. Review and approve generated emails before sending.`)
      setForm(EMPTY_FORM)
      setSelectedContacts([])
      await load()
    } catch (err: any) { setError(err.message) } finally { setBusy(false) }
  }

  const act = async (id: string, action: string, body?: unknown) => {
    setError('')
    setMessage('')
    try {
      const res = await api.post<any>(`/api/campaigns/${id}/${action}`, body)
      if (action === 'send') setMessage(`Queued ${res.queued} approved email(s). Only approved emails are sent.`)
      else if (action === 'generate') setMessage(`Generated ${res.generated}, updated ${res.updated}, skipped ${res.skipped}, suppressed ${res.suppressed}.`)
      else if (action === 'retry-failed') setMessage(`Requeued ${res.requeued} failed email(s).`)
      else setMessage(`Campaign ${action} completed.`)
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const remove = async (id: string) => {
    try {
      await api.delete(`/api/campaigns/${id}`)
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const toggleContact = (id: string) => setSelectedContacts((rows) =>
    rows.includes(id) ? rows.filter((r) => r !== id) : [...rows, id],
  )
  const set = (key: keyof typeof EMPTY_FORM, value: string | number) => setForm((f) => ({ ...f, [key]: value }))

  const connected = integrations.some((i) => i.status === 'connected')
  const allContactIds = contacts.map((c) => c.id)

  return (
    <div>
      <PageHeader
        title="Campaign dashboard"
        description="Create campaigns from your draft and contacts, generate personalized emails, then review and approve before sending."
        action={<Link to="/emails" className="text-sm font-medium text-brand-600 hover:underline">Review generated emails →</Link>}
      />
      {error && <div className="mb-4"><Alert>{error}</Alert></div>}
      {message && <div className="mb-4"><Alert type="success">{message}</Alert></div>}
      {!connected && (
        <div className="mb-4">
          <Alert type="info">
            No sending account connected yet. <Link to="/integrations" className="font-semibold underline">Connect Gmail or SMTP</Link> before sending.
          </Alert>
        </div>
      )}

      <Card>
        <h2 className="mb-4 text-lg font-semibold">New campaign</h2>
        <form onSubmit={create} className="space-y-5">
          <div className="grid gap-4 md:grid-cols-3">
            <Field label="Campaign name"><input className={inputClass} required value={form.name} onChange={(e) => set('name', e.target.value)} placeholder="e.g. Q1 outreach" /></Field>
            <Field label="Cold email draft" hint="Required to generate personalized emails">
              <select className={inputClass} value={form.draft_id} onChange={(e) => set('draft_id', e.target.value)} required>
                <option value="">Select a draft...</option>
                {drafts.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </Field>
            <Field label="Resume to attach & ground facts" hint="Optional">
              <select className={inputClass} value={form.resume_id} onChange={(e) => set('resume_id', e.target.value)}>
                <option value="">No resume attached</option>
                {resumes.map((r) => <option key={r.id} value={r.id}>{r.original_filename}</option>)}
              </select>
            </Field>
            <Field label="AI provider" hint="Blank uses your saved/server default; conservative templates if unavailable">
              <select className={inputClass} value={form.ai_provider} onChange={(e) => set('ai_provider', e.target.value)}>
                <option value="">Default / template fallback</option>
                <option value="none">Template only (no AI)</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
              </select>
            </Field>
            <Field label="AI model override"><input className={inputClass} value={form.ai_model} onChange={(e) => set('ai_model', e.target.value)} placeholder="optional" /></Field>
            <Field label="Tone override"><input className={inputClass} value={form.tone_override} onChange={(e) => set('tone_override', e.target.value)} placeholder="optional" /></Field>
            <Field label="Daily send limit">
              <input className={inputClass} type="number" min={1} max={100} value={form.daily_send_limit} onChange={(e) => set('daily_send_limit', Number(e.target.value))} />
            </Field>
            <Field label="Delay between sends (seconds)">
              <input className={inputClass} type="number" min={0} max={3600} value={form.delay_seconds} onChange={(e) => set('delay_seconds', Number(e.target.value))} />
            </Field>
            <Field label="Max automatic retries">
              <input className={inputClass} type="number" min={0} max={5} value={form.max_retries} onChange={(e) => set('max_retries', Number(e.target.value))} />
            </Field>
          </div>
          <div>
            <div className="mb-2 flex items-center justify-between">
              <span className="text-sm font-medium text-slate-700">Include contacts ({selectedContacts.length}/{contacts.length})</span>
              <div className="flex gap-3 text-xs">
                <button type="button" className="text-brand-600 hover:underline" onClick={() => setSelectedContacts(allContactIds)}>Select all</button>
                <button type="button" className="text-slate-500 hover:underline" onClick={() => setSelectedContacts([])}>Clear</button>
              </div>
            </div>
            {contacts.length === 0 ? (
              <p className="text-xs text-slate-500">No contacts yet — <Link to="/contacts" className="text-brand-600 underline">import contacts</Link> first.</p>
            ) : (
              <div className="max-h-44 overflow-y-auto rounded-lg border border-slate-200 p-2">
                {contacts.map((c) => (
                  <label key={c.id} className="flex items-center gap-2 rounded px-2 py-1 text-sm hover:bg-slate-50">
                    <input type="checkbox" checked={selectedContacts.includes(c.id)} onChange={() => toggleContact(c.id)} />
                    <span className="font-medium">{c.recipient_name || c.email}</span>
                    <span className="text-xs text-slate-500">{c.email}{c.company ? ` · ${c.company}` : ''}</span>
                  </label>
                ))}
              </div>
            )}
          </div>
          <Button type="submit" disabled={busy}>{busy ? 'Creating...' : 'Create campaign & generate emails'}</Button>
        </form>
      </Card>

      <Card className="mt-6">
        <h2 className="mb-4 text-lg font-semibold">Your campaigns ({campaigns.length})</h2>
        {campaigns.length === 0 ? (
          <p className="text-sm text-slate-500">No campaigns yet.</p>
        ) : (
          <div className="space-y-4">
            {campaigns.map((c) => {
              const s = stats[c.id]
              return (
                <div key={c.id} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-slate-900">{c.name}</span>
                        <Badge value={c.status} />
                      </div>
                      <div className="mt-1 text-xs text-slate-500">
                        Daily limit {c.daily_send_limit} · Delay {c.delay_seconds}s · Provider: {c.ai_provider || 'default'}
                        {c.pause_reason ? ` · ${c.pause_reason}` : ''}
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Button variant="secondary" onClick={() => act(c.id, 'generate', { force: true })}>Regenerate</Button>
                      {c.status === 'active' || c.status === 'paused' || c.status === 'completed'
                        ? <Button variant="secondary" onClick={() => act(c.id, 'pause')}>Pause</Button>
                        : <Button variant="secondary" onClick={() => act(c.id, 'resume')}>Resume</Button>}
                      <Button onClick={() => act(c.id, 'send')}>Send approved</Button>
                      <Button variant="ghost" onClick={() => act(c.id, 'retry-failed')}>Retry failed</Button>
                      <Button variant="ghost" onClick={() => remove(c.id)} title="Delete"><span className="text-rose-600">Delete</span></Button>
                    </div>
                  </div>
                  {s && (
                    <div className="mt-3 flex flex-wrap gap-2 text-xs">
                      <Badge value={`generated:${s.total_contacts}`} />
                      <Badge value={`approved:${s.approved}`} />
                      <Badge value={`pending approval:${s.pending_approval}`} />
                      <Badge value={`accepted by provider:${s.accepted_by_provider}`} />
                      <Badge value={`replied:${s.replied}`} />
                      <Badge value={`bounced:${s.bounced}`} />
                      <Badge value={`failed:${s.failed}`} />
                    </div>
                  )}
                  <p className="mt-2 text-[11px] text-slate-500">
                    "Accepted by provider" means the provider took the message for processing — it is not proof of inbox delivery.
                  </p>
                </div>
              )
            })}
          </div>
        )}
      </Card>
    </div>
  )
}
