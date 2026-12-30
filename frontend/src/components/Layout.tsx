import React, { useState } from 'react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'
import {
  BarChart3,
  FileText,
  FolderUp,
  LayoutDashboard,
  LogOut,
  Mail,
  Menu,
  PenSquare,
  Plug,
  Settings,
  User,
  X,
} from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { Stepper } from './ui'

const NAV = [
  { to: '/dashboard', label: 'Campaign Dashboard', icon: LayoutDashboard, step: 3 },
  { to: '/profile', label: 'User Profile', icon: User, step: 0 },
  { to: '/resume', label: 'Resume & Analysis', icon: FileText, step: 0 },
  { to: '/draft', label: 'Cold Email Editor', icon: PenSquare, step: 1 },
  { to: '/contacts', label: 'Contact Import', icon: FolderUp, step: 2 },
  { to: '/emails', label: 'Review & Approve', icon: Mail, step: 4 },
  { to: '/analytics', label: 'Analytics', icon: BarChart3, step: 7 },
  { to: '/integrations', label: 'Account & Integrations', icon: Plug, step: 5 },
]

export function Layout({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [mobileOpen, setMobileOpen] = useState(false)
  const activeStep = NAV.find((n) => location.pathname.startsWith(n.to))?.step ?? 0

  const handleLogout = async () => {
    await logout()
    navigate('/login')
  }

  const navList = (
    <nav className="mt-6 flex-1 space-y-1 px-3">
      {NAV.map(({ to, label, icon: Icon }) => (
        <NavLink
          key={to}
          to={to}
          onClick={() => setMobileOpen(false)}
          className={({ isActive }) =>
            `flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
              isActive ? 'bg-brand-50 text-brand-700' : 'text-slate-600 hover:bg-slate-100'
            }`
          }
        >
          <Icon size={18} />
          {label}
        </NavLink>
      ))}
    </nav>
  )

  return (
    <div className="min-h-screen bg-slate-50 lg:flex">
      {mobileOpen && (
        <div className="fixed inset-0 z-30 bg-slate-900/40 lg:hidden" onClick={() => setMobileOpen(false)} />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-slate-200 bg-white transition-transform lg:static lg:translate-x-0 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center justify-between px-5 py-5">
          <div className="flex items-center gap-2">
            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-600 text-white">
              <Mail size={18} />
            </span>
            <div>
              <div className="text-base font-bold leading-tight">ColdReach AI</div>
              <div className="text-[11px] text-slate-500">Outreach workspace</div>
            </div>
          </div>
          <button className="lg:hidden" onClick={() => setMobileOpen(false)} aria-label="Close menu">
            <X size={20} />
          </button>
        </div>
        {navList}
        <div className="border-t border-slate-200 p-4">
          <div className="mb-2 truncate text-sm font-medium text-slate-800">{user?.full_name}</div>
          <div className="mb-3 truncate text-xs text-slate-500">{user?.email}</div>
          <button onClick={handleLogout} className="flex items-center gap-2 text-sm text-slate-600 hover:text-rose-600">
            <LogOut size={16} /> Sign out
          </button>
        </div>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-5 py-3 lg:px-8">
          <button className="lg:hidden" onClick={() => setMobileOpen(true)} aria-label="Open menu">
            <Menu size={22} />
          </button>
          <div className="hidden text-sm text-slate-500 lg:block">
            Upload resume → Create email → Import contacts → Personalize → Review → Send → Track
          </div>
          <NavLink to="/integrations" className="flex items-center gap-1 text-sm text-slate-600 hover:text-brand-600">
            <Settings size={16} /> Settings
          </NavLink>
        </header>
        <main className="mx-auto max-w-7xl px-5 py-7 lg:px-8">
          <Stepper active={activeStep} />
          {children}
        </main>
      </div>
    </div>
  )
}
