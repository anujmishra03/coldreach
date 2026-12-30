import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Pencil, Trash2 } from 'lucide-react'
import { api } from '../api/client'
import { Alert, Button, Card, Field, PageHeader, inputClass } from '../components/ui'
import type { Draft } from '../types'

const EMPTY_DRAFT = {
  name: 'My cold email',
  original_body: '',
  purpose: '',
  target_job_role: '',
  tone: 'professional',
  important_points: [] as string[],
  do_not_change: [] as string[],
  desired_length: 'medium',
}

const TONES = ['professional', 'friendly', 'concise', 'warm', 'formal', 'direct']
const LENGTHS = ['short', 'medium', 'long']

function lines(list: string[]): string {
  return (list || []).join('\n')
}

function splitLines(text: string): string[] {
  return text.split('\n').map((s) => s.trim()).filter(Boolean)
}

export function DraftPage() {
  const [drafts, setDrafts] = useState<Draft[]>([])
  const [editingId, setEditingId] = useState<string | null>(null)
  const [form, setForm] = useState(EMPTY_DRAFT)
  const [importantText, setImportantText] = useState('')
  const [protectedText, setProtectedText] = useState('')
  const [parsed, setParsed] = useState<Record<string, unknown> | null>(null)
  const [parseSource, setParseSource] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () => api.get<Draft[]>('/api/drafts').then(setDrafts).catch((e) => setError(e.message))
  useEffect(() => { load() }, [])

  const payload = () => ({
    ...form,
    important_points: splitLines(importantText),
    do_not_change: splitLines(protectedText),
  })

  const selectForEdit = (d: Draft) => {
    setEditingId(d.id)
    setForm({
      name: d.name,
      original_body: d.original_body,
      purpose: d.purpose,
      target_job_role: d.target_job_role,
      tone: d.tone,
      important_points: d.important_points,
      do_not_change: d.do_not_change,
      desired_length: d.desired_length,
    })
    setImportantText(lines(d.important_points))
    setProtectedText(lines(d.do_not_change))
    setParsed(d.parsed_json)
    setError('')
    setMessage(`Editing "${d.name}".`)
  }

  const reset = () => {
    setEditingId(null)
    setForm(EMPTY_DRAFT)
    setImportantText('')
    setProtectedText('')
    setParsed(null)
    setParseSource('')
  }

  const parse = async () => {
    setError('')
    setMessage('')
    setBusy(true)
    try {
      const res = await api.post<{ parsed: Record<string, unknown>; source: string }>('/api/drafts/parse', payload())
      setParsed(res.parsed)
      setParseSource(res.source)
      setMessage('Draft structure analyzed. Review the extracted details below before saving.')
    } catch (err: any) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setMessage('')
    setBusy(true)
    try {
      if (editingId) {
        const updated = await api.put<Draft>(`/api/drafts/${editingId}`, payload())
        setMessage(`Draft "${updated.name}" updated.`)
      } else {
        const created = await api.post<Draft>('/api/drafts', payload())
        setMessage(`Draft "${created.name}" saved.`)
      }
      setParsed(null)
      await load()
      reset()
    } catch (err: any) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const remove = async (id: string) => {
    try {
      await api.delete(`/api/drafts/${id}`)
      if (editingId === id) reset()
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const set = (key: keyof typeof EMPTY_DRAFT, value: string) => setForm((f) => ({ ...f, [key]: value }))

  return (
    <div>
      <PageHeader
        title="Your cold email draft"
        description="Paste your own cold email and describe how personalization should adapt it. Your intent and protected phrases are preserved."
        action={<Link to="/dashboard" className="text-sm font-medium text-brand-600 hover:underline">Create campaign →</Link>}
      />
      {error && <div className="mb-4"><Alert>{error}</Alert></div>}
      {message && <div className="mb-4"><Alert type="success">{message}</Alert></div>}

      <form onSubmit={save} className="space-y-6">
        <Card>
          <h2 className="mb-4 text-lg font-semibold">{editingId ? 'Edit draft' : 'New draft'}</h2>
          <div className="grid gap-4 md:grid-cols-3">
            <Field label="Draft name">
              <input className={inputClass} value={form.name} onChange={(e) => set('name', e.target.value)} required />
            </Field>
            <Field label="Purpose" hint="Why you are reaching out">
              <input className={inputClass} value={form.purpose} onChange={(e) => set('purpose', e.target.value)} placeholder="e.g. Explore a collaboration" />
            </Field>
            <Field label="Target job role">
              <input className={inputClass} value={form.target_job_role} onChange={(e) => set('target_job_role', e.target.value)} placeholder="e.g. Hiring manager, founder" />
            </Field>
            <Field label="Tone">
              <select className={inputClass} value={form.tone} onChange={(e) => set('tone', e.target.value)}>
                {TONES.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </Field>
            <Field label="Desired length">
              <select className={inputClass} value={form.desired_length} onChange={(e) => set('desired_length', e.target.value)}>
                {LENGTHS.map((l) => <option key={l} value={l}>{l}</option>)}
              </select>
            </Field>
          </div>
          <div className="mt-4">
            <Field label="Your original cold email" hint="Required — personalization starts from this exact message, not a generic script.">
              <textarea
                className={inputClass}
                rows={9}
                value={form.original_body}
                onChange={(e) => set('original_body', e.target.value)}
                required
                minLength={10}
                placeholder="Paste your full subject and email body here..."
              />
            </Field>
          </div>
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <Field label="Important points to include" hint="One per line">
              <textarea className={inputClass} rows={4} value={importantText} onChange={(e) => setImportantText(e.target.value)} />
            </Field>
            <Field label="Do not change — exact phrases or facts" hint="One per line. These are protected verbatim.">
              <textarea className={inputClass} rows={4} value={protectedText} onChange={(e) => setProtectedText(e.target.value)} />
            </Field>
          </div>
          <div className="mt-5 flex flex-wrap gap-3">
            <Button type="submit" disabled={busy}>{busy ? 'Working...' : editingId ? 'Update draft' : 'Save draft'}</Button>
            <Button variant="secondary" onClick={parse} disabled={busy}>Analyze draft structure</Button>
            {editingId && <Button variant="ghost" onClick={reset}>Cancel edit</Button>}
          </div>
        </Card>
      </form>

      {parsed && (
        <Card className="mt-6">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-lg font-semibold">Parsed structure</h2>
            {parseSource && <span className="text-xs text-slate-500">Source: {parseSource}</span>}
          </div>
          <pre className="overflow-x-auto rounded-lg bg-slate-50 p-4 text-xs text-slate-700">{JSON.stringify(parsed, null, 2)}</pre>
        </Card>
      )}

      <Card className="mt-6">
        <h2 className="mb-4 text-lg font-semibold">Saved drafts</h2>
        {drafts.length === 0 ? (
          <p className="text-sm text-slate-500">No drafts yet. Add your own cold email above to begin.</p>
        ) : (
          <div className="divide-y divide-slate-100">
            {drafts.map((d) => (
              <div key={d.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div>
                  <div className="font-medium text-slate-800">{d.name}</div>
                  <div className="mt-1 text-xs text-slate-500">
                    {[d.purpose, d.target_job_role, d.tone, d.desired_length].filter(Boolean).join(' · ')}
                  </div>
                </div>
                <div className="flex gap-2">
                  <Button variant="secondary" onClick={() => selectForEdit(d)}><Pencil size={14} /> Edit</Button>
                  <Button variant="ghost" onClick={() => remove(d.id)} title="Delete"><Trash2 size={15} className="text-rose-600" /></Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  )
}
