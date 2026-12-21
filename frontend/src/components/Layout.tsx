import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "@/auth/useAuth";
import { useDue, useMe } from "@/api/hooks";

const link = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-1.5 text-sm font-medium ${
    isActive ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"
  }`;

export function Layout() {
  const { logout } = useAuth();
  const me = useMe();
  const due = useDue();
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center gap-2 px-4 py-2">
          <NavLink to="/" className="mr-4 text-lg font-semibold">
            Clip → 中文
          </NavLink>
          <nav className="flex gap-1">
            <NavLink to="/" end className={link}>
              Library
            </NavLink>
            <NavLink to="/review" className={link}>
              Review{due.data?.due_count ? ` (${due.data.due_count})` : ""}
            </NavLink>
            <NavLink to="/vocab" className={link}>
              Vocabulary
            </NavLink>
            <NavLink to="/search" className={link}>
              Search
            </NavLink>
          </nav>
          <div className="ml-auto flex items-center gap-3 text-sm text-slate-500">
            <span className="hidden sm:inline">{me.data?.email}</span>
            <button
              type="button"
              onClick={() => void logout()}
              className="rounded-md px-2 py-1 hover:bg-slate-100"
            >
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">
        <Outlet />
      </main>
    </div>
  );
}
