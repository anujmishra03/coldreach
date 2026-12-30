import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { Alert, Button, Card, Field, PageHeader, inputClass } from '../components/ui'
import type { Profile } from '../types'

const EMPTY: Profile = {
  user_id: '', full_name: '', email_address: '', phone: '', education: '', current_role: '',
  skills: [], projects: [], experience: [], achievements: [], technologies: [],
  portfolio_url: '', github_url: '', linkedin_url: '', additional_info: '', resume_summary: '',
  analysis_source: 'manual',
}

function toLines(items: string[]): string {
  return (items || []).join('\n')
}

function fromLines(value: string): string[] {
  return value.split('\n').map((s) => s.trim()).filter(Boolean)
}

export function ProfilePage() {
  const [profile, setProfile] = useState<Profile>(EMPTY)
  const [lists, setLists] = useState({ skills: '', projects: '', experience: '', achievements: '', technologies: '' })
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    api.get<Profile>('/api/profile').then((p) => {
      setProfile(p)
      setLists({
        skills: toLines(p.skills),
        projects: toLines(p.projects),
        experience: toLines(p.experience),
        achievements: toLines(p.achievements),
        technologies: toLines(p.technologies),
      })
    }).catch((e) => setError(e.message))
  }, [])

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setError('')
    setMessage('')
    try {
      const updated = await api.put<Profile>('/api/profile', {
        ...profile,
        skills: fromLines(lists.skills),
        projects: fromLines(lists.projects),
        experience: fromLines(lists.experience),
        achievements: fromLines(lists.achievements),
        technologies: fromLines(lists.technologies),
      })
      setProfile(updated)
      setMessage('Profile saved. AI personalization will use these details.')
    } catch (err: any) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const set = (key: keyof Profile, value: string) => setProfile((p) => ({ ...p, [key]: value }))

  return (
    <div>
      <PageHeader
        title="Your professional profile"
        description="Provide your details or upload a resume to fill these automatically. Review and correct anything extracted — nothing is invented."
        action={<span className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-600">Source: {profile.analysis_source}</span>}
      />
      {message && <div className="mb-4"><Alert type="success">{message}</Alert></div>}
      {error && <div className="mb-4"><Alert>{error}</Alert></div>}
      <form onSubmit={save} className="space-y-6">
        <Card>
          <h2 className="mb-4 text-lg font-semibold">Basic information</h2>
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Full name"><input className={inputClass} value={profile.full_name} onChange={(e) => set('full_name', e.target.value)} /></Field>
            <Field label="Email address"><input className={inputClass} type="email" value={profile.email_address} onChange={(e) => set('email_address', e.target.value)} /></Field>
            <Field label="Phone (optional)"><input className={inputClass} value={profile.phone} onChange={(e) => set('phone', e.target.value)} /></Field>
            <Field label="Current role or background"><input className={inputClass} value={profile.current_role} onChange={(e) => set('current_role', e.target.value)} /></Field>
            <Field label="Portfolio URL"><input className={inputClass} value={profile.portfolio_url} onChange={(e) => set('portfolio_url', e.target.value)} placeholder="https://..." /></Field>
            <Field label="GitHub URL"><input className={inputClass} value={profile.github_url} onChange={(e) => set('github_url', e.target.value)} placeholder="https://github.com/..." /></Field>
            <Field label="LinkedIn URL"><input className={inputClass} value={profile.linkedin_url} onChange={(e) => set('linkedin_url', e.target.value)} placeholder="https://linkedin.com/in/..." /></Field>
          </div>
          <div className="mt-4 grid gap-4">
            <Field label="Education"><textarea className={inputClass} rows={2} value={profile.education} onChange={(e) => set('education', e.target.value)} /></Field>
            <Field label="Additional professional information"><textarea className={inputClass} rows={3} value={profile.additional_info} onChange={(e) => set('additional_info', e.target.value)} /></Field>
            <Field label="Resume summary (from analysis)" hint="Factual extract from your uploaded resume"><textarea className={inputClass} rows={2} value={profile.resume_summary} onChange={(e) => set('resume_summary', e.target.value)} /></Field>
          </div>
        </Card>
        <Card>
          <h2 className="mb-1 text-lg font-semibold">Structured resume facts</h2>
          <p className="mb-4 text-xs text-slate-500">One item per line. These are used to personalize emails without inventing claims.</p>
          <div className="grid gap-4 md:grid-cols-2">
            {(['skills', 'technologies', 'projects', 'experience', 'achievements'] as const).map((key) => (
              <Field key={key} label={key[0].toUpperCase() + key.slice(1)}>
                <textarea className={inputClass} rows={4} value={lists[key]} onChange={(e) => setLists((l) => ({ ...l, [key]: e.target.value }))} />
              </Field>
            ))}
          </div>
        </Card>
        <div className="flex justify-end"><Button type="submit" disabled={saving}>{saving ? 'Saving...' : 'Save profile'}</Button></div>
      </form>
    </div>
  )
}
