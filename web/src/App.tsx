import { t, useLanguage } from "./i18n";
import { lazy, Suspense, useEffect, useState } from "react";
import { PageKey, UserProfile, fetchMe, workspaceSession } from "./api/client";
import { AppShell, NavItem } from "./components/AppShell";
import { AutoMlPage } from "./pages/AutoMlPage";
import { DocumentsPage } from "./pages/DocumentsPage";
const FlowPage = lazy(() => import("./pages/FlowPage").then(m => ({default:m.FlowPage})));
import { SystemSettings } from "./components/SystemSettings";
import { OverviewPage } from "./pages/OverviewPage";
import { ReviewDeskPage } from "./pages/ReviewDeskPage";

type ThemeMode = "light" | "dark";

const PAGE_META: Record<PageKey, Omit<NavItem, "key">> = {
  ringkasan: {
    group: "Operations",
    label: "Overview",
    hint: "Queue, metrics and capacity",
  },
  dokumen: {
    group: "Operations",
    label: "Documents",
    hint: "Upload, read and export",
  },
  tinjauan: {
    group: "Operations",
    label: "Review and audit",
    hint: "Verification and spot checks",
  },
  siklus: {
    group: "Quality and models",
    label: "AutoML and models",
    hint: "Monitoring, simulations and releases",
  },
  alur: {
    group: "Quality and models",
    label: "Agentic OCR",
    hint: "Workflow, rules and decisions",
  },
};

const PAGE_ORDER: PageKey[] = ["ringkasan", "dokumen", "tinjauan", "siklus", "alur"];

function isPageKey(value: string): value is PageKey {
  return value in PAGE_META;
}

function defaultAllowedPage(allowed: string[]): PageKey {
  const valid = allowed.filter(isPageKey);
  if (valid.includes("alur")) return "alur";
  return valid[0] ?? "dokumen";
}

function pageFromHash(allowed: string[]): PageKey {
  const cleaned = window.location.hash.replace(/^#\/?/, "").trim();
  if (isPageKey(cleaned) && allowed.includes(cleaned)) return cleaned;
  return defaultAllowedPage(allowed);
}

function roleShortLabel(user: UserProfile): string {
  return user.permissions.includes("doc:review") ? t("Reviewer access") : t("Limited access");
}

export function App() {
  const language = useLanguage();
  const [theme, setTheme] = useState<ThemeMode>(() => {
    const saved = window.localStorage.getItem("docintel_theme");
    return saved === "dark" ? "dark" : "light";
  });

  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<UserProfile | null>(null);
  const [managed,setManaged] = useState(false);
  const [failure, setFailure] = useState(false);

  const [documentId,setDocumentId] = useState("");
  const [activePage, setActivePage] = useState<PageKey>("ringkasan");

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    window.localStorage.setItem("docintel_theme", theme);
  }, [theme]);

  useEffect(() => {
    const controller = new AbortController();
    async function connect() {
      try {
        const {access_token:jwt,managed} = await workspaceSession(controller.signal);
        const profile = await fetchMe(jwt);
        if (controller.signal.aborted) return;
        setManaged(managed);
        setUser(profile);
        setToken(jwt);
        setFailure(false);
        setActivePage(pageFromHash(profile.allowed_pages));
      } catch {
        if (!controller.signal.aborted) setFailure(true);
      }
    }
    void connect();
    const refresh = window.setInterval(() => void connect(), 60 * 60 * 1000);
    return () => {
      controller.abort();
      window.clearInterval(refresh);
    };
  }, []);

  useEffect(() => {
    if (!user) {
      document.title = t("DocIntel Local");
      return;
    }
    document.title = `${t(PAGE_META[activePage].label)} | ${t("DocIntel Local")}`;
  }, [user, activePage, language]);

  useEffect(() => {
    const onHashChange = () => {
      if (user) setActivePage(pageFromHash(user.allowed_pages));
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, [user]);

  function navigateTo(page: PageKey) {
    if (user && !user.allowed_pages.includes(page)) return;
    window.location.hash = `#/${page}`;
    setActivePage(page);
  }

  const allowedSet = new Set((user?.allowed_pages || []).filter(isPageKey));
  const allowedPages: PageKey[] = PAGE_ORDER.filter((p) => allowedSet.has(p));

  const toggleTheme = () => setTheme((t) => (t === "light" ? "dark" : "light"));

  if (failure) return <main className="state-box boot-state" role="alert">
    <p>{t("Workspace unavailable. Open DocIntel at its local address or check the API service.")}</p>
    <button className="btn" onClick={() => window.location.reload()}>{t("Retry")}</button>
  </main>;
  if (!user || !token) return <div className="state-box boot-state" role="status">{t("Opening workspace...")}</div>;

  return (
    <AppShell
      items={allowedPages.map((p) => ({
        key: p,
        group: PAGE_META[p].group,
        label: t(PAGE_META[p].label),
        hint: t(PAGE_META[p].hint),
      }))}
      activeKey={activePage}
      onNavigate={(key) => {
        if (isPageKey(key)) navigateTo(key);
      }}
      userName={t("Local workspace")}
      userRole={roleShortLabel(user)}
      theme={theme}
      onToggleTheme={toggleTheme}
    >
      {activePage === "ringkasan" && managed && <SystemSettings/>}
      {activePage === "ringkasan" && (
        <OverviewPage token={token} allowedPages={allowedPages} onNavigate={navigateTo} />
      )}
      {activePage === "dokumen" && <DocumentsPage token={token} user={user} initialId={documentId} onSelect={setDocumentId} />}
      {activePage === "tinjauan" && (
        <ReviewDeskPage token={token} user={user} onNavigate={navigateTo} />
      )}
      {activePage === "siklus" && <AutoMlPage token={token} user={user} />}
      {activePage === "alur" && <Suspense fallback={<p>{t("Loading workflow studio...")}</p>}>
        <FlowPage token={token} user={user} documentId={documentId} onSelect={setDocumentId} onNavigate={navigateTo} />
      </Suspense>}
    </AppShell>
  );
}
