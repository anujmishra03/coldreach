import { useCallback, useEffect, useState } from 'react'
import { Check, RefreshCw, X } from 'lucide-react'
import { api } from '../api/client'
import { Alert, Badge, Button, Card, Field, PageHeader, inputClass } from '../components/ui'
import type { Campaign, GeneratedEmail } from '../types'

export function EmailsPage() {
  const [campaigns, setCampaigns] = useState<Campaign[]>([])
  const [emails, setEmails] = useState<GeneratedEmail[]>([])
  const [campaignFilter, setCampaignFilter] = useState('')
  const [approvalFilter, setApprovalFilter] = useState('')
  const [sendFilter, setSendFilter] = useState('')
  const [selected, setSelected] = useState<string[]>([])
  const [drafts, setDrafts] = useState<Record<string, { subject: string; body: string }>>({})
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => { api.get<Campaign[]>('/api/campaigns').then(setCampaigns).catch((e) => setError(e.message)) }, [])

  const load = useCallback(() => {
    const params = new URLSearchParams()
    if (campaignFilter) params.set('campaign_id', campaignFilter)
    if (approvalFilter) params.set('approval_status', approvalFilter)
    if (sendFilter) params.set('send_status', sendFilter)
    const query = params.toString()
    return api.get<GeneratedEmail[]>(`/api/emails${query ? `?${query}` : ''}`)
      .then((rows) => {
        setEmails(rows)
        setDrafts(Object.fromEntries(rows.map((r) => [r.id, { subject: r.subject, body: r.body }])))
      })
      .catch((e) => setError(e.message))
  }, [campaignFilter, approvalFilter, sendFilter])
  useEffect(() => { load() }, [load])

  const patch = async (id: string, data: Record<string, unknown>) => {
    setError('')
    setMessage('')
    try {
      await api.patch<GeneratedEmail>(`/api/emails/${id}`, data)
      setMessage('Email updated.')
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const regenerate = async (id: string) => {
    setError('')
    setMessage('')
    setBusy(true)
    try {
      await api.post<GeneratedEmail>(`/api/emails/${id}/regenerate`)
      setMessage('Email regenerated. Approval reset to pending — please review before approving.')
      await load()
    } catch (err: any) { setError(err.message) } finally { setBusy(false) }
  }

  const retry = async (id: string) => {
    try {
      await api.post(`/api/emails/${id}/retry`)
      setMessage('Email requeued for sending.')
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const bulk = async (action: string, approveAll = false) => {
    setError('')
    setMessage('')
    try {
      const query = approveAll ? '?approve_all=true' : (campaignFilter ? `?campaign_id=${campaignFilter}` : '')
      const res = await api.post<{ updated: number }>(`/api/emails/bulk${query}`, { email_ids: selected, action })
      setMessage(`${res.updated} email(s) marked ${action === 'approve' ? 'approved' : action}.`)
      setSelected([])
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const toggle = (id: string) => setSelected((rows) =>
    rows.includes(id) ? rows.filter((r) => r !== id) : [...rows, id],
  )
  const setDraft = (id: string, key: 'subject' | 'body', value: string) =>
    setDrafts((d) => ({ ...d, [id]: { ...d[id], [key]: value } }))

  const processed = (status: string) => ['accepted_by_provider', 'replied', 'bounced', 'sending'].includes(status)
  const dirty = (e: GeneratedEmail) => drafts[e.id] && (drafts[e.id].subject !== e.subject || drafts[e.id].body !== e.body)

  return (
    <div>
      <PageHeader
        title="Review, edit & approve emails"
        description="Every email is generated for a specific contact. Nothing is sent until you approve it. Editing or regenerating resets approval."
        action={<Button variant="secondary" onClick={() => { setSelected([]); load() }}>Refresh</Button>}
      />
      {error && <div className="mb-4"><Alert>{error}</Alert></div>}
      {message && <div className="mb-4"><Alert type="success">{message}</Alert></div>}

      <Card className="mb-6">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Campaign">
            <select className={inputClass + ' min-w-[180px]'} value={campaignFilter} onChange={(e) => setCampaignFilter(e.target.value)}>
              <option value="">All campaigns</option>
              {campaigns.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </Field>
          <Field label="Approval">
            <select className={inputClass} value={approvalFilter} onChange={(e) => setApprovalFilter(e.target.value)}>
              <option value="">All</option>
              <option value="pending">Pending</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
            </select>
          </Field>
          <Field label="Send status">
            <select className={inputClass} value={sendFilter} onChange={(e) => setSendFilter(e.target.value)}>
              <option value="">All</option>
              <option value="pending">Pending send</option>
              <option value="accepted_by_provider">Accepted by provider</option>
              <option value="bounced">Bounced</option>
              <option value="failed">Failed</option>
              <option value="replied">Replied</option>
              <option value="skipped">Skipped</option>
            </select>
          </Field>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-4">
          <span className="text-xs text-slate-500">{selected.length} selected · {emails.length} shown</span>
          <Button variant="secondary" disabled={selected.length === 0} onClick={() => bulk('approve')}>Approve selected</Button>
          <Button variant="secondary" disabled={selected.length === 0} onClick={() => bulk('reject')}>Reject selected</Button>
          <Button variant="ghost" disabled={emails.length === 0} onClick={() => bulk('approve', true)}>Approve all shown</Button>
        </div>
      </Card>

      {emails.length === 0 ? (
        <Card><p className="text-sm text-slate-500">No emails match these filters. Generate emails from a campaign first.</p></Card>
      ) : (
        <div className="space-y-4">
          {emails.map((e) => {
            const d = drafts[e.id] || { subject: e.subject, body: e.body }
            const locked = processed(e.send_status)
            return (
              <Card key={e.id}>
                <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
                  <label className="flex items-start gap-3">
                    <input type="checkbox" checked={selected.includes(e.id)} disabled={locked} onChange={() => toggle(e.id)} className="mt-1" />
                    <div>
                      <div className="font-semibold text-slate-900">
                        {e.recipient_name || e.recipient_email} <span className="font-normal text-slate-500">&lt;{e.recipient_email}&gt;</span>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        <Badge value={e.approval_status} />
                        <Badge value={e.send_status} />
                        <Badge value={e.personalization_status} />
                        {e.resume_attached && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700">resume attached</span>}
                        {e.conservative && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-800">conservative</span>}
                      </div>
                    </div>
                  </label>
                  <div className="flex flex-wrap gap-2">
                    <Button variant="secondary" disabled={locked || busy} onClick={() => regenerate(e.id)}><RefreshCw size={14} /> Regenerate</Button>
                    {e.send_status === 'failed' && <Button variant="secondary" onClick={() => retry(e.id)}>Retry send</Button>}
                    <Button variant="secondary" disabled={locked} onClick={() => patch(e.id, { approval_status: 'rejected' })}><X size={14} /> Reject</Button>
                    <Button disabled={locked || !!dirty(e)} onClick={() => patch(e.id, { approval_status: 'approved' })}><Check size={14} /> Approve</Button>
                  </div>
                </div>

                {e.personalization_notes && (
                  <p className="mb-3 text-xs text-slate-500">Notes: {e.personalization_notes}</p>
                )}
                {e.error_message && (
                  <div className="mb-3"><Alert type="error">{e.error_message}</Alert></div>
                )}

                <div className="grid gap-3">
                  <Field label="Subject">
                    <input className={inputClass} value={d.subject} disabled={locked} onChange={(ev) => setDraft(e.id, 'subject', ev.target.value)} />
                  </Field>
                  <Field label="Body">
                    <textarea className={inputClass} rows={7} value={d.body} disabled={locked} onChange={(ev) => setDraft(e.id, 'body', ev.target.value)} />
                  </Field>
                </div>
                {dirty(e) && !locked && (
                  <div className="mt-3 flex items-center gap-3">
                    <Button onClick={() => patch(e.id, { subject: d.subject, body: d.body })}>Save edits (resets approval)</Button>
                    <span className="text-xs text-amber-700">Saving changes requires fresh approval before sending.</span>
                  </div>
                )}
              </Card>
            )
          })}
        </div>
      )}
    </div>
  )
}
