import { useEffect, useState } from 'react'
import { Alert, Badge, Button, Card, PageHeader } from '../components/ui'
import { api } from '../api/client'
import type { Analytics } from '../types'

const TOTALS_LABELS: Record<string, string> = {
  total_contacts: 'Contacts',
  campaigns: 'Campaigns',
  emails_generated: 'Emails generated',
  emails_approved: 'Approved',
  emails_rejected: 'Rejected',
  emails_pending_approval: 'Pending approval',
  emails_sent: 'Accepted by provider',
  emails_pending: 'Queued / pending send',
  emails_failed: 'Failed',
  bounced: 'Bounced',
  replied: 'Replied',
}

export function AnalyticsPage() {
  const [analytics, setAnalytics] = useState<Analytics | null>(null)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () => api.get<Analytics>('/api/analytics').then(setAnalytics).catch((e) => setError(e.message))
  useEffect(() => { load() }, [])

  const detectReplies = async () => {
    setError('')
    setMessage('')
    setBusy(true)
    try {
      const res = await api.post<{ status: string; message?: string; replies_detected: number }>('/api/analytics/detect-replies')
      setMessage(res.message || `Reply check finished: ${res.replies_detected} new reply/replies detected.`)
      await load()
    } catch (err: any) { setError(err.message) } finally { setBusy(false) }
  }

  return (
    <div>
      <PageHeader
        title="Analytics & delivery signals"
        description="Understand exactly what happened to each message. Provider acceptance is not the same as confirmed inbox delivery."
        action={<Button variant="secondary" disabled={busy} onClick={detectReplies}>Check Gmail for replies</Button>}
      />
      {error && <div className="mb-4"><Alert>{error}</Alert></div>}
      {message && <div className="mb-4"><Alert type="success">{message}</Alert></div>}
      {!analytics ? (
        <Card><p className="text-sm text-slate-500">Loading analytics...</p></Card>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {Object.entries(TOTALS_LABELS).map(([key, label]) => (
              <Card key={key} className="!p-4">
                <div className="text-xs uppercase tracking-wide text-slate-500">{label}</div>
                <div className="mt-1 text-2xl font-bold text-slate-900">{analytics.totals[key] ?? 0}</div>
              </Card>
            ))}
          </div>

          <Card className="mt-6">
            <h2 className="mb-3 text-lg font-semibold">Metric definitions</h2>
            <dl className="space-y-2 text-sm">
              {Object.entries(analytics.definitions).map(([key, value]) => (
                <div key={key} className="flex flex-wrap gap-2 border-b border-slate-100 pb-2 last:border-0">
                  <dt className="w-44 font-medium text-slate-700">{key.replace(/_/g, ' ')}</dt>
                  <dd className="flex-1 text-slate-600">{value}</dd>
                </div>
              ))}
            </dl>
          </Card>

          <Card className="mt-6">
            <h2 className="mb-4 text-lg font-semibold">Per campaign</h2>
            {analytics.campaigns.length === 0 ? (
              <p className="text-sm text-slate-500">No campaigns yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 uppercase text-slate-500">
                    <tr>
                      <th className="p-2">Campaign</th><th className="p-2">Status</th><th className="p-2">Generated</th>
                      <th className="p-2">Approved</th><th className="p-2">Pending approval</th>
                      <th className="p-2">Accepted by provider</th><th className="p-2">Bounced</th><th className="p-2">Replied</th><th className="p-2">Failed</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {analytics.campaigns.map((c) => (
                      <tr key={c.id}>
                        <td className="p-2 font-medium text-slate-800">{c.name}</td>
                        <td className="p-2"><Badge value={String(c.status)} /></td>
                        <td className="p-2">{c.generated}</td>
                        <td className="p-2">{c.approved}</td>
                        <td className="p-2">{c.pending_approval}</td>
                        <td className="p-2">{c.accepted_by_provider}</td>
                        <td className="p-2">{c.bounced}</td>
                        <td className="p-2">{c.replied}</td>
                        <td className="p-2">{c.failed}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  )
}
