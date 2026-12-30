import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Download, RefreshCw, Trash2, Upload } from 'lucide-react'
import { api, getToken } from '../api/client'
import { Alert, Badge, Button, Card, PageHeader } from '../components/ui'
import type { Resume } from '../types'

export function ResumePage() {
  const [resumes, setResumes] = useState<Resume[]>([])
  const [selected, setSelected] = useState<Resume | null>(null)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [uploading, setUploading] = useState(false)

  const load = () => api.get<Resume[]>('/api/resumes').then(setResumes).catch((e) => setError(e.message))
  useEffect(() => { load() }, [])

  const upload = async (file: File) => {
    setError('')
    setMessage('')
    setUploading(true)
    try {
      const res = await api.upload<{ resume: Resume; extracted: Record<string, string[]>; source: string; message: string }>(
        '/api/resumes/upload', file, { apply_to_profile: 'true' },
      )
      setSelected(res.resume)
      setMessage(`${res.message} Review your profile to correct any extracted details.`)
      await load()
    } catch (err: any) {
      setError(err.message)
    } finally {
      setUploading(false)
    }
  }

  const reanalyze = async (id: string) => {
    try {
      const res = await api.post<{ resume: Resume; message: string }>(`/api/resumes/${id}/analyze`)
      setSelected(res.resume)
      setMessage(res.message)
      await load()
    } catch (err: any) { setError(err.message) }
  }

  const remove = async (id: string) => {
    try {
      await api.delete(`/api/resumes/${id}`)
      if (selected?.id === id) setSelected(null)
      await load()
    } catch (err: any) { setError(err.message) }
  }

  return (
    <div>
      <PageHeader
        title="Resume upload & AI analysis"
        description="Upload your own PDF resume. We extract readable text, identify structured facts, and let you review and correct your profile."
        action={<Link to="/profile" className="text-sm font-medium text-brand-600 hover:underline">Review profile →</Link>}
      />
      {error && <div className="mb-4"><Alert>{error}</Alert></div>}
      {message && <div className="mb-4"><Alert type="success">{message}</Alert></div>}

      <Card>
        <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 p-8 text-center hover:border-brand-500">
          <Upload className="text-brand-600" size={30} />
          <span className="mt-3 font-medium text-slate-800">
            {uploading ? 'Analyzing your PDF...' : 'Click to choose your resume PDF'}
          </span>
          <span className="mt-1 text-xs text-slate-500">PDF only · max 10 MB · text-based PDFs work best</span>
          <input
            type="file"
            accept="application/pdf,.pdf"
            className="hidden"
            disabled={uploading}
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) upload(f)
              e.target.value = ''
            }}
          />
        </label>
        <p className="mt-3 text-xs text-slate-500">
          If extraction fails (for example, a scanned image PDF), you can still enter everything manually in your profile.
        </p>
      </Card>

      {selected?.analysis_json && (
        <Card className="mt-6">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-lg font-semibold">Extracted facts — {selected.original_filename}</h2>
            <Badge value={selected.analysis_source} />
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            {Object.entries(selected.analysis_json).map(([key, value]) => (
              <div key={key} className="rounded-lg bg-slate-50 p-3">
                <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">{key}</div>
                <div className="mt-1 text-sm text-slate-800">
                  {Array.isArray(value) && value.length > 0 ? value.join(' · ') : (typeof value === 'string' && value) || 'Not found'}
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      <Card className="mt-6">
        <h2 className="mb-4 text-lg font-semibold">Uploaded resumes</h2>
        {resumes.length === 0 ? (
          <p className="text-sm text-slate-500">No resumes uploaded yet.</p>
        ) : (
          <div className="divide-y divide-slate-100">
            {resumes.map((r) => (
              <div key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div>
                  <div className="font-medium text-slate-800">{r.original_filename}</div>
                  <div className="mt-1 flex items-center gap-2 text-xs text-slate-500">
                    <Badge value={r.status} /> <Badge value={r.analysis_source} />
                    <span>{(r.size_bytes / 1024).toFixed(0)} KB · {new Date(r.created_at).toLocaleDateString()}</span>
                  </div>
                </div>
                <div className="flex gap-2">
                  <Button variant="secondary" onClick={() => setSelected(r)}>View extracted</Button>
                  <a
                    href={`/api/resumes/${r.id}/file`}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-700 hover:bg-slate-50"
                    onClick={(e) => {
                      e.preventDefault()
                      fetch(`/api/resumes/${r.id}/file`, { headers: { Authorization: `Bearer ${getToken()}` } })
                        .then((res) => res.blob())
                        .then((blob) => {
                          const url = URL.createObjectURL(blob)
                          const a = document.createElement('a')
                          a.href = url
                          a.download = r.original_filename
                          a.click()
                          URL.revokeObjectURL(url)
                        })
                    }}
                  ><Download size={15} /> PDF</a>
                  <Button variant="ghost" onClick={() => reanalyze(r.id)} title="Re-analyze"><RefreshCw size={15} /></Button>
                  <Button variant="ghost" onClick={() => remove(r.id)} title="Delete"><Trash2 size={15} className="text-rose-600" /></Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  )
}
