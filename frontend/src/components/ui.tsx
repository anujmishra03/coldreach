import React from 'react'

export function Card({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <div className={`rounded-xl border border-slate-200 bg-white p-6 shadow-sm ${className}`}>{children}</div>
}

export function PageHeader({
  title,
  description,
  action,
}: {
  title: string
  description?: string
  action?: React.ReactNode
}) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">{title}</h1>
        {description && <p className="mt-1 text-sm text-slate-600">{description}</p>}
      </div>
      {action}
    </div>
  )
}

export function Button({
  children,
  onClick,
  type = 'button',
  variant = 'primary',
  disabled = false,
  className = '',
  title,
}: {
  children: React.ReactNode
  onClick?: () => void
  type?: 'button' | 'submit'
  variant?: 'primary' | 'secondary' | 'danger' | 'ghost'
  disabled?: boolean
  className?: string
  title?: string
}) {
  const styles = {
    primary: 'bg-brand-600 text-white hover:bg-brand-700 disabled:bg-brand-300',
    secondary: 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50',
    danger: 'bg-rose-600 text-white hover:bg-rose-700',
    ghost: 'text-slate-600 hover:bg-slate-100',
  }
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      title={title}
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition disabled:cursor-not-allowed ${styles[variant]} ${className}`}
    >
      {children}
    </button>
  )
}

export function Field({
  label,
  hint,
  children,
}: {
  label: string
  hint?: string
  children: React.ReactNode
}) {
  return (
    <label className="block">
      <span className="mb-1 block text-sm font-medium text-slate-700">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  )
}

export const inputClass =
  'w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100'

const badgeStyles: Record<string, string> = {
  approved: 'bg-emerald-100 text-emerald-800',
  active: 'bg-emerald-100 text-emerald-800',
  connected: 'bg-emerald-100 text-emerald-800',
  accepted_by_provider: 'bg-sky-100 text-sky-800',
  replied: 'bg-violet-100 text-violet-800',
  rejected: 'bg-rose-100 text-rose-800',
  failed: 'bg-rose-100 text-rose-800',
  bounced: 'bg-rose-100 text-rose-800',
  error: 'bg-rose-100 text-rose-800',
  paused: 'bg-amber-100 text-amber-800',
  pending: 'bg-slate-100 text-slate-700',
  draft: 'bg-slate-100 text-slate-700',
  completed: 'bg-emerald-100 text-emerald-800',
  template_fallback: 'bg-amber-100 text-amber-800',
  ai_generated: 'bg-indigo-100 text-indigo-800',
  skipped: 'bg-slate-100 text-slate-600',
}

export function Badge({ value }: { value: string }) {
  return (
    <span
      className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-medium ${
        badgeStyles[value] || 'bg-slate-100 text-slate-700'
      }`}
    >
      {value.replace(/_/g, ' ')}
    </span>
  )
}

export function Alert({ type = 'error', children }: { type?: 'error' | 'success' | 'info'; children: React.ReactNode }) {
  const styles = {
    error: 'border-rose-200 bg-rose-50 text-rose-800',
    success: 'border-emerald-200 bg-emerald-50 text-emerald-800',
    info: 'border-sky-200 bg-sky-50 text-sky-800',
  }
  return <div className={`rounded-lg border px-4 py-3 text-sm ${styles[type]}`}>{children}</div>
}

export const WORKFLOW_STEPS = [
  'Upload Resume',
  'Create Email',
  'Import Contacts',
  'AI Personalization',
  'Review Emails',
  'Connect Gmail',
  'Send Approved',
  'Track Results',
]

export function Stepper({ active }: { active: number }) {
  return (
    <div className="mb-6 overflow-x-auto">
      <ol className="flex min-w-max items-center gap-2 text-xs">
        {WORKFLOW_STEPS.map((step, idx) => (
          <li key={step} className="flex items-center gap-2">
            <span
              className={`flex h-6 w-6 items-center justify-center rounded-full font-semibold ${
                idx <= active ? 'bg-brand-600 text-white' : 'bg-slate-200 text-slate-600'
              }`}
            >
              {idx + 1}
            </span>
            <span className={idx <= active ? 'font-medium text-slate-800' : 'text-slate-500'}>{step}</span>
            {idx < WORKFLOW_STEPS.length - 1 && <span className="mx-1 text-slate-300">→</span>}
          </li>
        ))}
      </ol>
    </div>
  )
}
