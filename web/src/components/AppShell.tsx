import { ReactNode, useEffect, useState } from "react";

export interface NavItem {
  key: string;
  label: string;
  hint: string;
}

interface Props {
  items: NavItem[];
  activeKey: string;
  onNavigate: (key: string) => void;
  userName: string;
  userRole: string;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onLogout: () => void;
  children: ReactNode;
}

const ICON_PATHS: Record<string, string> = {
  dokumen: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6",
  alur: "M3 5h6v5H3zM15 14h6v5h-6zM9 7.5h3.5a2.5 2.5 0 0 1 2.5 2.5v4",
};

function NavIcon({ name }: { name: string }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
      <path d={ICON_PATHS[name] ?? ICON_PATHS.dokumen} fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/** The signed-in frame: a side rail on wide screens, a top bar with a slide-down menu on phones. */
export function AppShell({ items, activeKey, onNavigate, userName, userRole, theme, onToggleTheme, onLogout, children }: Props) {
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const go = (key: string) => {
    setMenuOpen(false);
    onNavigate(key);
  };

  return (
    <div className="shell">
      <a href="#main-content" className="skip-link">
        Lewati ke konten utama
      </a>

      <aside className="rail" data-open={menuOpen ? "true" : "false"}>
        <div className="rail-top">
          <span className="brand">
            <span className="brand-mark" aria-hidden="true" />
            DocIntel
          </span>
          <button
            type="button"
            className="rail-menu-btn"
            aria-expanded={menuOpen}
            aria-controls="rail-body"
            onClick={() => setMenuOpen((v) => !v)}
          >
            {menuOpen ? "Tutup" : "Menu"}
          </button>
        </div>

        <div id="rail-body" className="rail-body">
          <nav className="rail-nav" aria-label="Navigasi utama">
            {items.map((item) => (
              <a
                key={item.key}
                href={`#/${item.key}`}
                className="rail-link"
                aria-current={activeKey === item.key ? "page" : undefined}
                onClick={(e) => {
                  e.preventDefault();
                  go(item.key);
                }}
              >
                <NavIcon name={item.key} />
                <span>
                  <span className="rail-link-label">{item.label}</span>
                  <span className="rail-link-hint">{item.hint}</span>
                </span>
              </a>
            ))}
          </nav>

          <div className="rail-foot">
            <p className="rail-private">Semua data tetap di komputer ini. Tidak ada yang dikirim ke internet.</p>
            <div className="rail-user">
              <span className="rail-user-name">{userName}</span>
              <span className="rail-user-role">{userRole}</span>
            </div>
            <div className="rail-actions">
              <button type="button" className="rail-btn" onClick={onToggleTheme}>
                {theme === "light" ? "Mode gelap" : "Mode terang"}
              </button>
              <button type="button" className="rail-btn" onClick={onLogout}>
                Keluar
              </button>
            </div>
          </div>
        </div>
      </aside>

      <main id="main-content" className="shell-main">
        {children}
      </main>
    </div>
  );
}
