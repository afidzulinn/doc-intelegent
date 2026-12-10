import { ReactNode, useEffect, useRef, useState } from "react";

export interface NavItem {
  key: string;
  group: "Operations" | "Quality & Models";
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

/* Custom geometric ledger icons matching the brand-mark stroke weight (1.8px) */
const ICON_PATHS: Record<string, string> = {
  ringkasan: "M4 5h16M4 10h7v9H4zM14 10h6v4h-6zM14 16h6v3h-6z",
  dokumen: "M6 3h8l5 5v13H6zM14 3v5h5M9 13h7M9 17h5",
  tinjauan: "M5 4h14v16H5zM8.5 9.5l2 2 4.5-4.5M8.5 15.5h7",
  siklus: "M4 12a8 8 0 0 1 13.7-5.6M20 4v4.5h-4.5M20 12a8 8 0 0 1-13.7 5.6M4 20v-4.5h4.5",
  alur: "M3 5h6v5H3zM15 14h6v5h-6zM9 7.5h3.5a2.5 2.5 0 0 1 2.5 2.5v4",
};

const GROUP_ORDER: Array<NavItem["group"]> = ["Operations", "Quality & Models"];

function NavIcon({ name }: { name: string }) {
  return (
    <svg viewBox="0 0 24 24" width="19" height="19" aria-hidden="true">
      <path
        d={ICON_PATHS[name] ?? ICON_PATHS.dokumen}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function CollapseIcon({ collapsed }: { collapsed: boolean }) {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
      <path
        d={collapsed ? "M9 6l6 6-6 6" : "M15 6l-6 6 6 6"}
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** Signed-in shell: grouped dark navigation rail with desktop collapse and phone drawer. */
export function AppShell({
  items,
  activeKey,
  onNavigate,
  userName,
  userRole,
  theme,
  onToggleTheme,
  onLogout,
  children,
}: Props) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    return window.localStorage.getItem("docintel_rail_collapsed") === "true";
  });
  const menuBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    window.localStorage.setItem("docintel_rail_collapsed", collapsed ? "true" : "false");
  }, [collapsed]);

  useEffect(() => {
    if (!menuOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setMenuOpen(false);
        menuBtnRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [menuOpen]);

  const go = (key: string) => {
    setMenuOpen(false);
    onNavigate(key);
  };

  const groups = GROUP_ORDER.map((groupName) => ({
    name: groupName,
    items: items.filter((item) => item.group === groupName),
  })).filter((g) => g.items.length > 0);

  return (
    <div className="shell" data-collapsed={collapsed ? "true" : "false"}>
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <aside className="rail" data-open={menuOpen ? "true" : "false"}>
        <header className="rail-top">
          <span className="brand">
            <span className="brand-mark" aria-hidden="true" />
            <span className="brand-text">DocIntel</span>
          </span>

          <button
            type="button"
            className="rail-collapse-btn"
            aria-expanded={!collapsed}
            aria-label={collapsed ? "Expand navigation sidebar" : "Collapse navigation sidebar"}
            title={collapsed ? "Expand navigation" : "Collapse navigation"}
            onClick={() => setCollapsed((v) => !v)}
          >
            <CollapseIcon collapsed={collapsed} />
          </button>

          <button
            ref={menuBtnRef}
            type="button"
            className="rail-menu-btn"
            aria-expanded={menuOpen}
            aria-controls="rail-body"
            onClick={() => setMenuOpen((v) => !v)}
          >
            {menuOpen ? "Close" : "Menu"}
          </button>
        </header>

        <div id="rail-body" className="rail-body">
          <nav className="rail-nav" aria-label="Main navigation">
            {groups.map((group) => (
              <div key={group.name} className="rail-group" role="group" aria-label={group.name}>
                <span className="rail-group-label">{group.name}</span>
                {group.items.map((item) => (
                  <a
                    key={item.key}
                    href={`#/${item.key}`}
                    className="rail-link"
                    aria-current={activeKey === item.key ? "page" : undefined}
                    aria-label={collapsed ? `${item.label}: ${item.hint}` : undefined}
                    title={collapsed ? `${item.label}: ${item.hint}` : undefined}
                    onClick={(e) => {
                      e.preventDefault();
                      go(item.key);
                    }}
                  >
                    <NavIcon name={item.key} />
                    <span className="rail-link-text">
                      <span className="rail-link-label">{item.label}</span>
                      <span className="rail-link-hint">{item.hint}</span>
                    </span>
                  </a>
                ))}
              </div>
            ))}
          </nav>

          <div className="rail-foot">
            <p className="rail-private">
              Runs locally with no internet access. All documents and models stay on this machine.
            </p>
            <div className="rail-user">
              <span className="rail-user-name">{userName}</span>
              <span className="rail-user-role">{userRole}</span>
            </div>
            <div className="rail-actions">
              <button
                type="button"
                className="rail-btn"
                aria-label={theme === "light" ? "Switch to dark mode" : "Switch to light mode"}
                title={theme === "light" ? "Dark mode" : "Light mode"}
                onClick={onToggleTheme}
              >
                {collapsed ? (theme === "light" ? "Dark" : "Light") : theme === "light" ? "Dark mode" : "Light mode"}
              </button>
              <button
                type="button"
                className="rail-btn"
                aria-label="Sign out of session"
                title="Sign out"
                onClick={onLogout}
              >
                Sign out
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
