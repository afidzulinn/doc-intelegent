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
import { BenchmarkPage } from "./pages/BenchmarkPage";
import { ClientWorkspace } from "./workspace/ClientWorkspace";

type ThemeMode = "light" | "dark";

type Route = PageKey | "alur/studio" | "siklus/benchmark";
/** A sub-page is allowed when its parent page is: "alur/studio" follows "alur". */
const parentOf = (route: string) => route.split("/")[0] as PageKey;
const PAGE_META: Record<Route, Omit<NavItem, "key">> = {
  ringkasan: {
    group: "Advanced",
    label: "Overview",
    hint: "Queue, metrics and capacity",
  },
  dokumen: {
    group: "Workspace",
    label: "Document archive",
    hint: "Upload, read and export",
  },
  tinjauan: {
    group: "Workspace",
    label: "Review queue",
    hint: "Verification and spot checks",
  },
  siklus: {
    group: "Advanced",
    label: "Models and quality",
    hint: "Monitoring, simulations and releases",
  },
  alur: {
    group: "Workspace",
    label: "Process documents",
    hint: "Upload, verify and download",
  },
  "alur/studio": {
    group: "Advanced",
    label: "Workflow studio",
    hint: "Workflow, rules and decisions",
  },
  "siklus/benchmark": {
    group: "Advanced",
    label: "Benchmark",
    hint: "Evaluation results against labelled documents",
  },
};

const PAGE_ORDER: Route[] = ["alur", "dokumen", "tinjauan", "ringkasan", "alur/studio", "siklus", "siklus/benchmark"];

function isPageKey(value: string): value is PageKey {
  return !value.includes("/") && Object.hasOwn(PAGE_META, value);
}

function defaultAllowedPage(allowed: string[]): PageKey {
  const valid = allowed.filter(isPageKey);
  if (valid.includes("alur")) return "alur";
  return valid[0] ?? "dokumen";
}

function pageFromHash(allowed: string[]): Route {
  const cleaned = window.location.hash.replace(/^#\/?/, "").trim();
  if ((cleaned === "alur/studio" || cleaned === "siklus/benchmark") && allowed.includes(parentOf(cleaned))) return cleaned;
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
  const [activePage, setActivePage] = useState<Route>("alur");
  const [reviewId, setReviewId] = useState("");

  function syncRoute(profile: UserProfile) {
    const id = window.location.hash.match(/^#\/alur\/periksa\/([a-zA-Z0-9_-]{1,80})$/)?.[1];
    const selected = profile.allowed_pages.includes("alur") ? id ?? "" : "";
    setReviewId(selected);
    if (selected) setDocumentId(selected);
    setActivePage(pageFromHash(profile.allowed_pages));
  }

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
        syncRoute(profile);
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
      if (user) syncRoute(user);
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, [user]);

  function navigateTo(page: Route) {
    if (user && !user.allowed_pages.includes(parentOf(page))) return;
    window.location.hash = `#/${page}`;
    setReviewId("");
    setActivePage(page);
  }

  const allowedSet = new Set((user?.allowed_pages || []).filter(isPageKey));
  const routes = PAGE_ORDER.filter(p => allowedSet.has(parentOf(p)));
  const allowedPages = routes.filter(isPageKey);

  const toggleTheme = () => setTheme((t) => (t === "light" ? "dark" : "light"));

  if (failure) return <main className="state-box boot-state" role="alert">
    <p>{t("Workspace unavailable. Open DocIntel at its local address or check the API service.")}</p>
    <button className="btn" onClick={() => window.location.reload()}>{t("Retry")}</button>
  </main>;
  if (!user || !token) return <div className="state-box boot-state" role="status">{t("Opening workspace...")}</div>;

  return (
    <AppShell
      items={routes.map((p) => ({
        key: p,
        group: PAGE_META[p].group,
        label: t(PAGE_META[p].label),
        hint: t(PAGE_META[p].hint),
      }))}
      activeKey={activePage}
      onNavigate={(key) => {
        if (Object.hasOwn(PAGE_META, key)) navigateTo(key as Route);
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
      {activePage === "siklus/benchmark" && <BenchmarkPage token={token} />}
      {activePage === "alur" && <ClientWorkspace token={token} user={user} selected={reviewId}
        onOpen={id => { window.location.hash = "#/alur/periksa/" + encodeURIComponent(id); }}
        onBack={() => navigateTo("alur")} onDetails={() => navigateTo("dokumen")}
        onStudio={() => navigateTo("alur/studio")} />}
      {activePage === "alur/studio" && <Suspense fallback={<p>{t("Loading workflow studio...")}</p>}>
        <FlowPage token={token} user={user} documentId={documentId} onSelect={setDocumentId} onNavigate={navigateTo} />
      </Suspense>}
    </AppShell>
  );
}
