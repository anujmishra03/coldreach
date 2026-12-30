import { Link } from 'react-router-dom'
import { CheckCircle2, Mail, ShieldCheck, Sparkles, Upload } from 'lucide-react'
import { WORKFLOW_STEPS } from '../components/ui'

export function LandingPage() {
  return (
    <div className="min-h-screen bg-gradient-to-b from-white to-slate-50">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-6">
        <div className="flex items-center gap-2 font-bold text-slate-900">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-600 text-white">
            <Mail size={18} />
          </span>
          ColdReach AI
        </div>
        <div className="flex gap-3">
          <Link to="/login" className="rounded-lg px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">
            Log in
          </Link>
          <Link to="/register" className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700">
            Get started
          </Link>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 pb-20">
        <section className="py-14 text-center">
          <span className="inline-flex items-center gap-2 rounded-full bg-brand-50 px-4 py-1.5 text-xs font-medium text-brand-700">
            <Sparkles size={14} /> Your resume, your draft, your contacts, your inbox
          </span>
          <h1 className="mx-auto mt-6 max-w-3xl text-4xl font-bold tracking-tight text-slate-900 sm:text-5xl">
            Personalized cold email outreach, powered by your own information
          </h1>
          <p className="mx-auto mt-5 max-w-2xl text-lg text-slate-600">
            Upload your resume, paste your own cold email, import your contacts, and review individually
            personalized emails before sending them through your own Gmail or SMTP account.
          </p>
          <div className="mt-8 flex justify-center gap-3">
            <Link to="/register" className="rounded-lg bg-brand-600 px-6 py-3 text-sm font-semibold text-white hover:bg-brand-700">
              Create free account
            </Link>
            <Link to="/login" className="rounded-lg border border-slate-300 bg-white px-6 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50">
              Sign in
            </Link>
          </div>
        </section>

        <section className="grid gap-5 md:grid-cols-3">
          <div className="rounded-xl border border-slate-200 bg-white p-6">
            <Upload className="text-brand-600" size={24} />
            <h3 className="mt-3 font-semibold">Grounded in your resume</h3>
            <p className="mt-2 text-sm text-slate-600">
              PDF extraction and structured analysis turn your own resume into an editable profile.
              No invented experience, degrees, or achievements.
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-6">
            <Sparkles className="text-brand-600" size={24} />
            <h3 className="mt-3 font-semibold">Preserves your original email</h3>
            <p className="mt-2 text-sm text-slate-600">
              AI adapts your greeting, context, and role fit while keeping your intent, tone, and
              protected phrases. Works offline with conservative templates too.
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-6">
            <ShieldCheck className="text-brand-600" size={24} />
            <h3 className="mt-3 font-semibold">Approval-gated sending</h3>
            <p className="mt-2 text-sm text-slate-600">
              Nothing is sent automatically. Review, edit, approve, pause campaigns, respect
              suppression lists, and send from your own connected account.
            </p>
          </div>
        </section>

        <section className="mt-14 rounded-2xl border border-slate-200 bg-white p-8">
          <h2 className="text-center text-xl font-semibold">One simple workflow</h2>
          <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {WORKFLOW_STEPS.map((step, idx) => (
              <div key={step} className="flex items-center gap-3 rounded-lg bg-slate-50 p-3">
                <span className="flex h-7 w-7 items-center justify-center rounded-full bg-brand-600 text-xs font-bold text-white">
                  {idx + 1}
                </span>
                <span className="text-sm font-medium text-slate-800">{step}</span>
              </div>
            ))}
          </div>
          <div className="mt-6 flex items-center justify-center gap-2 text-xs text-slate-500">
            <CheckCircle2 size={14} /> Provider acceptance is clearly distinguished from delivery. No spam or evasion features.
          </div>
        </section>
      </main>
    </div>
  )
}
