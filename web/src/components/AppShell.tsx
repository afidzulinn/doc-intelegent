import { LanguageSwitch } from "./LanguageSwitch";
import { Box, ChartColumn, ChartNoAxesColumn, FileText, Folder, Layers, Moon, Network, Sun } from "lucide-react";
import { t } from "../i18n";
import { Fragment, ReactNode } from "react";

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
  "alur/studio": Network, siklus: Box, "siklus/benchmark": ChartNoAxesColumn,
};

function initials(name: string): string {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]?.toUpperCase()).join("") || "?";
}

/** Workspace shell after the Aksara reference: white top bar, underlined tabs, page below. */
export function AppShell({ items, activeKey, onNavigate, userName, userRole, theme, onToggleTheme, children }: Props) {
  return (
    <div className="shell">
      <a href="#main-content" className="skip-link" onClick={e => {
        e.preventDefault();
        document.getElementById("main-content")?.focus();
      }}>
        {t("Skip to main content")}
      </a>

      <header className="topbar">
        <span className="brand">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="2"
              strokeLinecap="round" strokeLinejoin="round">
              <path d="M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5M7 16l5-9 5 9M5 13h14" />
            </svg>
          </span>
          <span className="brand-text">DocIntel</span>
        </span>

        <nav className="topnav" aria-label={t("Main navigation")}>
          {items.map((item, i) => {
            const Icon = icons[item.key] ?? FileText;
            const newGroup = i > 0 && items[i - 1].group !== item.group;
            return (
              <Fragment key={item.key}>
                {newGroup && <span className="topnav-divider" aria-hidden="true" />}
                <a href={`#/${item.key}`} className="topnav-link" title={item.hint}
                  aria-current={activeKey === item.key ? "page" : undefined}
                  onClick={e => { e.preventDefault(); onNavigate(item.key); }}>
                  <Icon size={18} strokeWidth={1.8} aria-hidden="true" />
                  <span>{item.label}</span>
                </a>
              </Fragment>
            );
          })}
        </nav>

        <div className="topbar-end">
          <LanguageSwitch compact />
          <button type="button" className="icon-btn"
            aria-label={theme === "light" ? t("Enable dark mode") : t("Enable light mode")}
            title={theme === "light" ? t("Dark mode") : t("Light mode")}
            onClick={onToggleTheme}>
            {theme === "light" ? <Moon size={18} aria-hidden="true" /> : <Sun size={18} aria-hidden="true" />}
          </button>
          <span className="pill topbar-role">{userRole}</span>
          <span className="avatar" title={`${userName}, ${userRole}`} aria-label={`${userName}, ${userRole}`} role="img">
            {initials(userName)}
          </span>
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="shell-main">
        {children}
      </main>
    </div>
  );
}
