import { Clapperboard, FolderOpen, LayoutDashboard, LogOut, Menu, PlusCircle, Settings, X } from 'lucide-react'
import { useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'

const NAV = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/projects/new', label: 'New Project', icon: PlusCircle, end: true },
  { to: '/projects', label: 'Projects', icon: FolderOpen, end: true },
  { to: '/settings', label: 'Settings', icon: Settings, end: true },
]

function NavItems({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav className="space-y-1">
      {NAV.map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          onClick={onNavigate}
          className={({ isActive }) =>
            `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition ${
              isActive
                ? 'bg-brand-50 text-brand-700 dark:bg-brand-600/15 dark:text-brand-200'
                : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white'
            }`
          }
        >
          <Icon className="h-4 w-4" />
          {label}
        </NavLink>
      ))}
    </nav>
  )
}

function Brand() {
  return (
    <div className="flex items-center gap-2">
      <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-600 text-white shadow-sm">
        <Clapperboard className="h-5 w-5" />
      </div>
      <div className="leading-tight">
        <div className="text-sm font-bold">Bangla Reels</div>
        <div className="bn text-xs text-slate-500 dark:text-slate-400">বাংলা রিলস হারনেস</div>
      </div>
    </div>
  )
}

export function Layout() {
  const { user, logout } = useAuth()
  const [open, setOpen] = useState(false)

  const userBox = (
    <div className="border-t border-slate-200 pt-4 dark:border-slate-800">
      <div className="truncate text-sm font-medium">{user?.full_name || user?.email}</div>
      <div className="truncate text-xs text-slate-500 dark:text-slate-400">
        {user?.email} · <span className="capitalize">{user?.role}</span>
      </div>
      <button
        type="button"
        onClick={logout}
        className="mt-3 inline-flex items-center gap-2 text-sm text-slate-500 hover:text-brand-600 dark:text-slate-400"
      >
        <LogOut className="h-4 w-4" /> Sign out
      </button>
    </div>
  )

  return (
    <div className="min-h-screen lg:flex">
      {/* Desktop sidebar */}
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col justify-between border-r border-slate-200 bg-white p-4 lg:flex dark:border-slate-800 dark:bg-slate-900">
        <div className="space-y-6">
          <Brand />
          <NavItems />
        </div>
        {userBox}
      </aside>

      {/* Mobile top bar */}
      <header className="sticky top-0 z-40 border-b border-slate-200 bg-white/90 backdrop-blur lg:hidden dark:border-slate-800 dark:bg-slate-900/90">
        <div className="flex items-center justify-between px-4 py-3">
          <Brand />
          <button
            type="button"
            className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
            onClick={() => setOpen((o) => !o)}
            aria-label={open ? 'Close menu' : 'Open menu'}
            aria-expanded={open}
          >
            {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
        {open && (
          <div className="space-y-4 border-t border-slate-200 px-4 py-4 dark:border-slate-800">
            <NavItems onNavigate={() => setOpen(false)} />
            {userBox}
          </div>
        )}
      </header>

      <main className="min-w-0 flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
        <div className="mx-auto max-w-7xl">
          <Outlet />
        </div>
      </main>
    </div>
  )
}
