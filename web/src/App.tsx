import { useEffect, useState } from "react";
import { UserProfile, fetchMe, loginApi } from "./api/client";
import { AppShell } from "./components/AppShell";
import { DocumentsPage } from "./pages/DocumentsPage";
import { FlowPage } from "./pages/FlowPage";
import { LoginPage } from "./pages/LoginPage";

type PageKey = "dokumen" | "alur";
type ThemeMode = "light" | "dark";

const PAGE_LABELS: Record<PageKey, string> = {
  dokumen: "Dokumen",
  alur: "Alur Dokumen",
};

const PAGE_HINTS: Record<PageKey, string> = {
  dokumen: "Unggah dan cek hasil baca",
  alur: "Ikuti perjalanan satu berkas",
};

function isPageKey(value: string): value is PageKey {
  return value in PAGE_LABELS;
}

function pageFromHash(allowed: string[]): PageKey {
  const cleaned = window.location.hash.replace(/^#\/?/, "").trim();
  if (isPageKey(cleaned) && allowed.includes(cleaned)) return cleaned;
  return allowed.find(isPageKey) ?? "dokumen";
}

function roleShortLabel(user: UserProfile): string {
  return user.permissions.includes("doc:review") ? "Akses penuh" : "Akses terbatas";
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

  const [activePage, setActivePage] = useState<PageKey>("dokumen");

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
    document.title = `${PAGE_LABELS[activePage]} | DocIntel Lokal`;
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
      setLoginError(err instanceof Error ? err.message : "Gagal masuk ke sesi lokal.");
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
    window.location.hash = `#/${page}`;
    setActivePage(page);
  }

  // Pages the server allows that this build knows; an older server may still list removed pages
  const allowedPages: PageKey[] = (user?.allowed_pages || []).filter(isPageKey);

  const toggleTheme = () => setTheme((t) => (t === "light" ? "dark" : "light"));

  if (authChecking) {
    return (
      <div className="state-box boot-state" role="status">
        Memeriksa sesi...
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
      items={allowedPages.map((p) => ({ key: p, label: PAGE_LABELS[p], hint: PAGE_HINTS[p] }))}
      activeKey={activePage}
      onNavigate={(key) => navigateTo(key as PageKey)}
      userName={user.username}
      userRole={roleShortLabel(user)}
      theme={theme}
      onToggleTheme={toggleTheme}
      onLogout={handleLogout}
    >
      {activePage === "dokumen" && <DocumentsPage token={token} user={user} />}
      {activePage === "alur" && <FlowPage token={token} user={user} />}
    </AppShell>
  );
}
