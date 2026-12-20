import { LanguageSwitch } from "./LanguageSwitch";
import { Box, ChartColumn, FileText, Folder, Layers, Moon, Network, Sun } from "lucide-react";
import { t } from "../i18n";
import { ReactNode, useEffect, useRef, useState } from "react";

export interface NavItem {
  key: string;
  group: "Workspace" | "Advanced";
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
  children: ReactNode;
}

const icons: Record<string, typeof FileText> = {
  alur: FileText, dokumen: Folder, tinjauan: Layers, ringkasan: ChartColumn,
  "alur/studio": Network, siklus: Box,
};

const GROUP_ORDER: Array<NavItem["group"]> = ["Workspace", "Advanced"];

function NavIcon({ name }: { name: string }) {
  const Icon = icons[name] ?? FileText;
  return <Icon size={20} strokeWidth={1.8} aria-hidden="true" />;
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

/** Local workspace shell: grouped dark navigation rail with desktop collapse and phone drawer. */
export function AppShell({
  items,
  activeKey,
  onNavigate,
  userName,
  userRole,
  theme,
  onToggleTheme,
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
    name: t(groupName),
    items: items.filter((item) => item.group === groupName),
  })).filter((g) => g.items.length > 0);

  return (
    <div className="shell" data-collapsed={collapsed ? "true" : "false"}>
      <a href="#main-content" className="skip-link" onClick={e => {
        e.preventDefault();
        document.getElementById("main-content")?.focus();
      }}>
        {t("Skip to main content")}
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
            aria-label={collapsed ? t("Expand navigation sidebar") : t("Collapse navigation sidebar")}
            title={collapsed ? t("Expand navigation") : t("Collapse navigation")}
            onClick={() => setCollapsed((v) => !v)}
          >
            <CollapseIcon collapsed={collapsed} />
          </button>

          <LanguageSwitch compact />
          <button
            ref={menuBtnRef}
            type="button"
            className="rail-menu-btn"
            aria-expanded={menuOpen}
            aria-controls="rail-body"
            onClick={() => setMenuOpen((v) => !v)}
          >
            {menuOpen ? t("Close") : "Menu"}
          </button>
        </header>

        <div id="rail-body" className="rail-body">
          <nav className="rail-nav" aria-label={t("Main navigation")}>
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
                    title={item.hint}
                    onClick={(e) => {
                      e.preventDefault();
                      go(item.key);
                    }}
                  >
                    <NavIcon name={item.key} />
                    <span className="rail-link-text">
                      <span className="rail-link-label">{item.label}</span>
                    </span>
                  </a>
                ))}
              </div>
            ))}
          </nav>

          <div className="rail-foot">
            <div className="rail-user">
              <span className="rail-user-name">{userName}</span>
              <span className="rail-user-role">{userRole}</span>
            </div>
            <LanguageSwitch />
            <div className="rail-actions">
              <button
                type="button"
                className="rail-btn"
                aria-label={theme === "light" ? t("Enable dark mode") : t("Enable light mode")}
                title={theme === "light" ? t("Dark mode") : t("Light mode")}
                onClick={onToggleTheme}
              >
                {theme === "light" ? <Moon size={18} aria-hidden="true" /> : <Sun size={18} aria-hidden="true" />}
                <span>{theme === "light" ? t("Dark mode") : t("Light mode")}</span>
              </button>
            </div>
          </div>
        </div>
      </aside>

      <main id="main-content" tabIndex={-1} className="shell-main">
        {children}
      </main>
    </div>
  );
}
