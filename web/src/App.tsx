import { lazy, Suspense, useEffect, useState } from "react";
import { PageKey, UserProfile, fetchMe, loginApi } from "./api/client";
import { AppShell, NavItem } from "./components/AppShell";
import { AutoMlPage } from "./pages/AutoMlPage";
import { DocumentsPage } from "./pages/DocumentsPage";
const FlowPage = lazy(() => import("./pages/FlowPage").then(m => ({default:m.FlowPage})));
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ReviewDeskPage } from "./pages/ReviewDeskPage";

type ThemeMode = "light" | "dark";

const PAGE_META: Record<PageKey, Omit<NavItem, "key">> = {
  ringkasan: {
    group: "Operasional",
    label: "Ringkasan",
    hint: "Antrean, pengukuran, kapasitas",
  },
  dokumen: {
    group: "Operasional",
    label: "Dokumen",
    hint: "Unggah, baca, dan ekspor",
  },
  tinjauan: {
    group: "Operasional",
    label: "Tinjauan dan audit",
    hint: "Verifikasi dan audit acak",
  },
  siklus: {
    group: "Mutu dan model",
    label: "AutoML dan model",
    hint: "Pemantauan, simulasi, rilis",
  },
  alur: {
    group: "Mutu dan model",
    label: "Studio alur",
    hint: "Kanvas dan jejak dokumen",
  },
};

const PAGE_ORDER: PageKey[] = ["ringkasan", "dokumen", "tinjauan", "siklus", "alur"];

function isPageKey(value: string): value is PageKey {
  return value in PAGE_META;
}

function defaultAllowedPage(allowed: string[]): PageKey {
  const valid = allowed.filter(isPageKey);
  if (valid.includes("ringkasan")) return "ringkasan";
  return valid[0] ?? "dokumen";
}

function pageFromHash(allowed: string[]): PageKey {
  const cleaned = window.location.hash.replace(/^#\/?/, "").trim();
  if (isPageKey(cleaned) && allowed.includes(cleaned)) return cleaned;
  return defaultAllowedPage(allowed);
}

function roleShortLabel(user: UserProfile): string {
  return user.permissions.includes("doc:review") ? "Full access" : "Read-only access";
}

export function App() {
  const [theme, setTheme] = useState<ThemeMode>(() => {
    const saved = window.localStorage.getItem("docintel_theme");
    return saved === "dark" ? "dark" : "light";
  });

  const [token, setToken] = useState<string | null>(() => window.sessionStorage.getItem("docintel_token"));
  const [user, setUser] = useState<UserProfile | null>(null);
  const [authChecking, setAuthChecking] = useState<boolean>(() => Boolean(window.sessionStorage.getItem("docintel_token")));

  const [loginBusy, setLoginBusy] = useState(false);
  const [loginError, setLoginError] = useState<string | null>(null);

  const [activePage, setActivePage] = useState<PageKey>("ringkasan");

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    window.localStorage.setItem("docintel_theme", theme);
  }, [theme]);

  useEffect(() => {
    if (!token) {
      setUser(null);
      setAuthChecking(false);
      return;
    }
    let mounted = true;
    setAuthChecking(true);
    fetchMe(token)
      .then((profile) => {
        if (!mounted) return;
        setUser(profile);
        setActivePage(pageFromHash(profile.allowed_pages));
      })
      .catch(() => {
        if (!mounted) return;
        window.sessionStorage.removeItem("docintel_token");
        setToken(null);
        setUser(null);
      })
      .finally(() => {
        if (mounted) setAuthChecking(false);
      });
    return () => {
      mounted = false;
    };
  }, [token]);

  useEffect(() => {
    if (!user) {
      document.title = "Masuk | DocIntel Lokal";
      return;
    }
    document.title = `${PAGE_META[activePage].label} | DocIntel Lokal`;
  }, [user, activePage]);

  useEffect(() => {
    const onHashChange = () => {
      if (user) setActivePage(pageFromHash(user.allowed_pages));
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, [user]);

  async function performLogin(u: string, p: string) {
    setLoginBusy(true);
    setLoginError(null);
    try {
      const jwt = await loginApi(u.trim(), p);
      window.sessionStorage.setItem("docintel_token", jwt);
      setToken(jwt);
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Gagal masuk ke aplikasi lokal.");
    } finally {
      setLoginBusy(false);
    }
  }

  function handleLogout() {
    window.sessionStorage.removeItem("docintel_token");
    window.history.replaceState(null, "", window.location.pathname);
    setToken(null);
    setUser(null);
  }

  function navigateTo(page: PageKey) {
    if (user && !user.allowed_pages.includes(page)) return;
    window.location.hash = `#/${page}`;
    setActivePage(page);
  }

  const allowedSet = new Set((user?.allowed_pages || []).filter(isPageKey));
  const allowedPages: PageKey[] = PAGE_ORDER.filter((p) => allowedSet.has(p));

  const toggleTheme = () => setTheme((t) => (t === "light" ? "dark" : "light"));

  if (authChecking) {
    return (
      <div className="state-box boot-state" role="status">
        Checking local session...
      </div>
    );
  }

  if (!user || !token) {
    return (
      <LoginPage
        busy={loginBusy}
        error={loginError}
        theme={theme}
        onToggleTheme={toggleTheme}
        onLogin={(u, p) => void performLogin(u, p)}
      />
    );
  }

  return (
    <AppShell
      items={allowedPages.map((p) => ({
        key: p,
        group: PAGE_META[p].group,
        label: PAGE_META[p].label,
        hint: PAGE_META[p].hint,
      }))}
      activeKey={activePage}
      onNavigate={(key) => {
        if (isPageKey(key)) navigateTo(key);
      }}
      userName={user.username}
      userRole={roleShortLabel(user)}
      theme={theme}
      onToggleTheme={toggleTheme}
      onLogout={handleLogout}
    >
      {activePage === "ringkasan" && (
        <OverviewPage token={token} allowedPages={allowedPages} onNavigate={navigateTo} />
      )}
      {activePage === "dokumen" && <DocumentsPage token={token} user={user} />}
      {activePage === "tinjauan" && (
        <ReviewDeskPage token={token} user={user} onNavigate={navigateTo} />
      )}
      {activePage === "siklus" && <AutoMlPage token={token} user={user} />}
      {activePage === "alur" && <Suspense fallback={<p>Memuat studio alur...</p>}>
        <FlowPage token={token} user={user} onNavigate={navigateTo} />
      </Suspense>}
    </AppShell>
  );
}
