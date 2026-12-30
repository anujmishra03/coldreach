import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { FolderUp, Plus, Trash2 } from 'lucide-react'
import { api } from '../api/client'
import { Alert, Badge, Button, Card, Field, PageHeader, inputClass } from '../components/ui'
import type { Contact, ImportPreview, ImportPreviewRow } from '../types'

const EMPTY_CONTACT = {
  company: '',
  recipient_name: '',
  email: '',
  job_role: '',
  company_description: '',
  additional_context: '',
}

interface Suppression {
  email: string
  reason: string
  created_at: string
}

function commitPayload(row: ImportPreviewRow) {
  return {
    company: row.company,
    recipient_name: row.recipient_name,
    email: row.email,
    job_role: row.job_role,
    company_description: row.company_description,
    additional_context: row.additional_context,
  }
}

export function ContactsPage() {
  const [contacts, setContacts] = useState<Contact[]>([])
  const [suppressions, setSuppressions] = useState<Suppression[]>([])
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [selectedRows, setSelectedRows] = useState<number[]>([])
  const [manual, setManual] = useState(EMPTY_CONTACT)
  const [suppressEmail, setSuppressEmail] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () => Promise.all([
    api.get<Contact[]>('/api/contacts'),
    api.get<Suppression[]>('/api/contacts/suppressions'),
  ]).then(([c, s]) => { setContacts(c); setSuppressions(s) }).catch((e) => setError(e.message))
  useEffect(() => { load() }, [])

  const uploadPreview = async (file: File) => {
    setError('')
    setMessage('')
    setBusy(true)
    try {
      const res = await api.upload<ImportPreview>('/api/contacts/import/preview', file)
      setPreview(res)
      setSelectedRows(res.rows.filter((r) => r.valid && !r.is_duplicate).map((r) => r.row_number))
    } catch (err: any) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const commit = async () => {
    if (!preview) return
    const rows = preview.rows.filter((r) => selectedRows.includes(r.row_number) && r.valid && !r.is_duplicate)
    if (rows.length === 0) { setError('Select at least one valid, non-duplicate row.'); return }
    setError('')
    setBusy(true)
    try {
      const res = await api.post<{ added: number; skipped: number }>('/api/contacts/import/commit', {
        rows: rows.map(commitPayload),
      })
      setMessage(`Imported ${res.added} contact(s), skipped ${res.skipped} duplicate(s).`)
      setPreview(null)
      setSelectedRows([])
      await load()
    } catch (err: any) { setError(err.message) } finally { setBusy(false) }
  }

  const addManual = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setMessage('')
    try {
      await api.post<Contact>('/api/contacts', manual)
      setManual(EMPTY_CONTACT)
      setMessage('Contact added.')
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const remove = async (id: string) => {
    try {
      await api.delete(`/api/contacts/${id}`)
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const addSuppression = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      await api.post('/api/contacts/suppressions', { email: suppressEmail, reason: 'manual' })
      setSuppressEmail('')
      setMessage('Address added to your suppression list.')
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const removeSuppression = async (email: string) => {
    try {
      await api.delete(`/api/contacts/suppressions/${encodeURIComponent(email)}`)
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const toggleRow = (num: number) => setSelectedRows((rows) =>
    rows.includes(num) ? rows.filter((r) => r !== num) : [...rows, num],
  )

  return (
    <div>
      <PageHeader
        title="Contact import & address book"
        description="Upload CSV or Excel files, review validation warnings and duplicates, then commit only the rows you choose."
        action={<Link to="/dashboard" className="text-sm font-medium text-brand-600 hover:underline">Create campaign →</Link>}
      />
      {error && <div className="mb-4"><Alert>{error}</Alert></div>}
      {message && <div className="mb-4"><Alert type="success">{message}</Alert></div>}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <div className="mb-3 flex items-center gap-2">
            <FolderUp className="text-brand-600" size={20} />
            <h2 className="text-lg font-semibold">Import CSV / Excel</h2>
          </div>
          <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 p-6 text-center hover:border-brand-500">
            <span className="font-medium text-slate-800">{busy ? 'Reading file...' : 'Choose .csv, .xlsx, or .xls'}</span>
            <span className="mt-1 text-xs text-slate-500">
              Recognized headers: email, recipient_name, company, job_role, company_description, additional_context
            </span>
            <input
              type="file"
              accept=".csv,.xlsx,.xls,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              className="hidden"
              disabled={busy}
              onChange={(e) => { const f = e.target.files?.[0]; if (f) uploadPreview(f); e.target.value = '' }}
            />
          </label>
          <p className="mt-3 text-xs text-slate-500">
            Missing company or recipient name produces a warning, not a blocker — personalization will simply avoid assuming details.
          </p>
        </Card>

        <Card>
          <div className="mb-3 flex items-center gap-2">
            <Plus className="text-brand-600" size={20} />
            <h2 className="text-lg font-semibold">Add a contact manually</h2>
          </div>
          <form onSubmit={addManual} className="grid gap-3 sm:grid-cols-2">
            <Field label="Email *"><input className={inputClass} type="email" required value={manual.email} onChange={(e) => setManual({ ...manual, email: e.target.value })} /></Field>
            <Field label="Recipient name"><input className={inputClass} value={manual.recipient_name} onChange={(e) => setManual({ ...manual, recipient_name: e.target.value })} /></Field>
            <Field label="Company"><input className={inputClass} value={manual.company} onChange={(e) => setManual({ ...manual, company: e.target.value })} /></Field>
            <Field label="Job role"><input className={inputClass} value={manual.job_role} onChange={(e) => setManual({ ...manual, job_role: e.target.value })} /></Field>
            <Field label="Company description"><input className={inputClass} value={manual.company_description} onChange={(e) => setManual({ ...manual, company_description: e.target.value })} /></Field>
            <Field label="Additional context"><input className={inputClass} value={manual.additional_context} onChange={(e) => setManual({ ...manual, additional_context: e.target.value })} /></Field>
            <div className="sm:col-span-2"><Button type="submit">Add contact</Button></div>
          </form>
        </Card>
      </div>

      {preview && (
        <Card className="mt-6">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold">Import preview</h2>
              <p className="mt-1 text-xs text-slate-500">
                {preview.total_rows} rows · {preview.valid_rows} valid · {preview.invalid_rows} invalid · {preview.duplicate_rows} duplicates
              </p>
            </div>
            <div className="flex gap-2">
              <Button onClick={commit} disabled={busy}>Commit {selectedRows.length} selected</Button>
              <Button variant="ghost" onClick={() => { setPreview(null); setSelectedRows([]) }}>Discard</Button>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="p-2">Import</th><th className="p-2">Row</th><th className="p-2">Email</th>
                  <th className="p-2">Name</th><th className="p-2">Company</th><th className="p-2">Role</th><th className="p-2">Notes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {preview.rows.map((r) => {
                  const selectable = r.valid && !r.is_duplicate
                  return (
                    <tr key={r.row_number} className={selectable ? '' : 'bg-slate-50 text-slate-400'}>
                      <td className="p-2">
                        <input type="checkbox" checked={selectedRows.includes(r.row_number)} disabled={!selectable} onChange={() => toggleRow(r.row_number)} />
                      </td>
                      <td className="p-2">{r.row_number}</td>
                      <td className="p-2">{r.email}</td>
                      <td className="p-2">{r.recipient_name}</td>
                      <td className="p-2">{r.company}</td>
                      <td className="p-2">{r.job_role}</td>
                      <td className="p-2">
                        {r.is_duplicate && <Badge value="duplicate" />}
                        {r.errors.map((err) => <div key={err} className="text-rose-600">{err}</div>)}
                        {r.warnings.map((warn) => <div key={warn} className="text-amber-700">{warn}</div>)}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <Card className="mt-6">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold">Address book ({contacts.length})</h2>
        </div>
        {contacts.length === 0 ? (
          <p className="text-sm text-slate-500">No contacts yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr><th className="p-2">Email</th><th className="p-2">Name</th><th className="p-2">Company</th><th className="p-2">Role</th><th className="p-2">Source</th><th className="p-2" /></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {contacts.map((c) => (
                  <tr key={c.id}>
                    <td className="p-2 font-medium text-slate-800">{c.email}</td>
                    <td className="p-2">{c.recipient_name || '—'}</td>
                    <td className="p-2">{c.company || '—'}</td>
                    <td className="p-2">{c.job_role || '—'}</td>
                    <td className="p-2"><Badge value={c.source} /></td>
                    <td className="p-2 text-right"><Button variant="ghost" onClick={() => remove(c.id)} title="Delete"><Trash2 size={15} className="text-rose-600" /></Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card className="mt-6">
        <h2 className="mb-1 text-lg font-semibold">Suppression list</h2>
        <p className="mb-4 text-xs text-slate-500">Suppressed addresses are excluded from personalization and sending. One-click unsubscribe links add addresses here automatically.</p>
        <form onSubmit={addSuppression} className="mb-4 flex flex-wrap gap-2">
          <input className={inputClass + ' max-w-sm'} type="email" required value={suppressEmail} onChange={(e) => setSuppressEmail(e.target.value)} placeholder="person@example.com" />
          <Button type="submit">Suppress address</Button>
        </form>
        {suppressions.length === 0 ? (
          <p className="text-sm text-slate-500">No suppressed addresses.</p>
        ) : (
          <div className="divide-y divide-slate-100">
            {suppressions.map((s) => (
              <div key={s.email} className="flex items-center justify-between py-2 text-sm">
                <span>{s.email} <span className="ml-2 text-xs text-slate-500">({s.reason})</span></span>
                <Button variant="ghost" onClick={() => removeSuppression(s.email)}>Remove</Button>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  )
}
