import { FormEvent, useEffect, useState } from "react";
import { UserProfile, fetchMe, loginApi } from "./api/client";
import { ChatPage } from "./pages/ChatPage";
import { DocumentsPage } from "./pages/DocumentsPage";
import { EvaluationPage } from "./pages/EvaluationPage";
import { SizingPage } from "./pages/SizingPage";

type PageKey = "dokumen" | "chat" | "evaluasi" | "sizing";
type ThemeMode = "light" | "dark";

const PAGE_LABELS: Record<PageKey, string> = {
  dokumen: "Dokumen & OCR",
  chat: "Tanya Jawab RAG",
  evaluasi: "Evaluasi Model",
  sizing: "Benchmark & Sizing",
};

const DEMO_ACCOUNTS = [
  {
    username: "klien-demo",
    roleLabel: "Tampilan Klien Demo (Petugas Operasional)",
    desc: "Akses Dokumen & Chat pada tenant exim-demo. NIK disamarkan dan halaman KTP/KK mentah dibatasi.",
  },
  {
    username: "reviewer-demo",
    roleLabel: "Tampilan Reviewer Kepatuhan (PII & Verifikasi)",
    desc: "Akses Dokumen & Chat ditambah izin verifikasi field serta pembukaan crop/halaman sensitif.",
  },
  {
    username: "evaluator-admin",
    roleLabel: "Tampilan Evaluator & Admin Kapasitas",
    desc: "Akses penuh keempat halaman termasuk Evaluasi ground truth DATA DEMO dan Kalkulator Sizing GPU.",
  },
];

function pageFromHash(allowed: PageKey[]): PageKey {
  const cleaned = window.location.hash.replace(/^#\/?/, "").trim() as PageKey;
  if (allowed.includes(cleaned)) return cleaned;
  return allowed[0] || "dokumen";
}

export function App() {
  const [theme, setTheme] = useState<ThemeMode>(() => {
    const saved = window.localStorage.getItem("docintel_theme");
    return saved === "dark" ? "dark" : "light";
  });

  const [token, setToken] = useState<string | null>(() => window.sessionStorage.getItem("docintel_token"));
  const [user, setUser] = useState<UserProfile | null>(null);
  const [authChecking, setAuthChecking] = useState<boolean>(() => Boolean(window.sessionStorage.getItem("docintel_token")));

  const [username, setUsername] = useState("klien-demo");
  const [password, setPassword] = useState("EximDemo2026!");
  const [loginBusy, setLoginBusy] = useState(false);
  const [loginError, setLoginError] = useState<string | null>(null);

  const [activePage, setActivePage] = useState<PageKey>("dokumen");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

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
        const target = pageFromHash(profile.allowed_pages);
        setActivePage(target);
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
      document.title = "Masuk | DocIntel Lokal Eximbank";
      return;
    }
    document.title = `${PAGE_LABELS[activePage]} | DocIntel Lokal`;
  }, [user, activePage]);

  useEffect(() => {
    const onHashChange = () => {
      if (!user) return;
      setActivePage(pageFromHash(user.allowed_pages));
      setMobileMenuOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && mobileMenuOpen) {
        setMobileMenuOpen(false);
      }
    };
    window.addEventListener("hashchange", onHashChange);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("hashchange", onHashChange);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [user, mobileMenuOpen]);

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

  function handleLoginSubmit(e: FormEvent) {
    e.preventDefault();
    void performLogin(username, password);
  }

  function handleLogout() {
    window.sessionStorage.removeItem("docintel_token");
    // Drop the previous account's page so the next login starts on its own first allowed page.
    window.history.replaceState(null, "", window.location.pathname);
    setToken(null);
    setUser(null);
    setMobileMenuOpen(false);
  }

  function navigateTo(page: PageKey) {
    window.location.hash = `#/${page}`;
    setActivePage(page);
    setMobileMenuOpen(false);
  }

  const allowedPages: PageKey[] = user?.allowed_pages || [];

  return (
    <div>
      <a href="#main-content" className="skip-link">
        Lewati ke konten utama
      </a>

      <header className="app-header">
        <div className="header-inner">
          <div className="brand-group">
            <a href="#/dokumen" className="brand-wordmark" onClick={() => user && navigateTo("dokumen")}>
              DocIntel Lokal
            </a>
            <span className="brand-subtitle">Pemrosesan Dokumen &amp; RAG On-Premise Terisolasi</span>
          </div>

          {user && (
            <nav className="nav-desktop" aria-label="Navigasi halaman utama">
              {allowedPages.map((p) => (
                <button
                  key={p}
                  type="button"
                  className="nav-btn"
                  aria-current={activePage === p ? "page" : undefined}
                  onClick={() => navigateTo(p)}
                >
                  {PAGE_LABELS[p]}
                </button>
              ))}
            </nav>
          )}

          <div className="header-actions">
            <button
              type="button"
              className="header-action-btn"
              onClick={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
            >
              {theme === "light" ? "Mode Gelap" : "Mode Terang"}
            </button>

            {user && (
              <>
                <span style={{ fontSize: "0.82rem", color: "var(--text-header-muted)" }}>
                  {user.username} ({user.view_mode === "evaluator" ? "Evaluator/Admin" : user.role === "reviewer" ? "Reviewer PII" : "Demo Klien"})
                </span>
                <button type="button" className="header-action-btn" onClick={handleLogout}>
                  Keluar Sesi
                </button>
                <button
                  type="button"
                  className="header-action-btn mobile-menu-toggle"
                  aria-expanded={mobileMenuOpen}
                  aria-controls="mobile-nav-panel"
                  onClick={() => setMobileMenuOpen((v) => !v)}
                >
                  {mobileMenuOpen ? "Tutup Menu" : "Menu Halaman"}
                </button>
              </>
            )}
          </div>
        </div>

        {user && (
          <nav
            id="mobile-nav-panel"
            className="mobile-nav-sheet"
            data-open={mobileMenuOpen ? "true" : "false"}
            aria-label="Navigasi seluler"
          >
            {allowedPages.map((p) => (
              <button
                key={p}
                type="button"
                className="nav-btn"
                aria-current={activePage === p ? "page" : undefined}
                onClick={() => navigateTo(p)}
              >
                {PAGE_LABELS[p]}
              </button>
            ))}
          </nav>
        )}
      </header>

      <main id="main-content" className="app-main">
        {authChecking ? (
          <div className="state-box" role="status">
            Memeriksa sesi dan hak akses pengguna...
          </div>
        ) : !user || !token ? (
          <div className="login-shell">
            <section className="panel" aria-labelledby="login-heading">
              <h1 id="login-heading" className="page-title" style={{ marginBottom: "8px" }}>
                Masuk ke Portal DocIntel Lokal
              </h1>
              <p className="page-lead" style={{ marginBottom: "16px" }}>
                Seluruh dokumen, ekstraksi OCR, pencarian hybrid, dan inferensi model berjalan 100% lokal di mesin ini
                dengan pemisahan izin berbasis peran (RBAC) dan PostgreSQL Row-Level Security.
              </p>

              <form onSubmit={handleLoginSubmit} style={{ display: "grid", gap: "12px" }}>
                <div className="field-group">
                  <label htmlFor="login-username" className="field-label">
                    Nama Pengguna
                  </label>
                  <input
                    id="login-username"
                    type="text"
                    autoComplete="username"
                    className="field-input"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    required
                  />
                </div>

                <div className="field-group">
                  <label htmlFor="login-password" className="field-label">
                    Kata Sandi
                  </label>
                  <input
                    id="login-password"
                    type="password"
                    autoComplete="current-password"
                    className="field-input"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                  />
                </div>

                {loginError && (
                  <div className="state-box state-error" role="alert">
                    <strong>Gagal masuk:</strong> {loginError}
                  </div>
                )}

                <button type="submit" className="btn btn-primary" disabled={loginBusy}>
                  {loginBusy ? "Memverifikasi Akun..." : "Masuk ke Sistem"}
                </button>
              </form>
            </section>

            <section className="panel" aria-labelledby="quick-accounts-heading">
              <h2 id="quick-accounts-heading" className="panel-title">
                Pilih Akun Pengujian Hak Akses (Satu Klik)
              </h2>
              <p style={{ margin: "0 0 12px", fontSize: "0.88rem", color: "var(--text-secondary)" }}>
                Gunakan tiga profil di bawah untuk memverifikasi pemisahan tampilan klien operasional, petugas review PII,
                dan evaluator kapasitas.
              </p>
              <div style={{ display: "grid", gap: "10px" }}>
                {DEMO_ACCOUNTS.map((acc) => (
                  <div key={acc.username} className="panel-subtle">
                    <div style={{ fontWeight: 700, fontSize: "0.94rem" }}>{acc.roleLabel}</div>
                    <div className="mono-num" style={{ fontSize: "0.8rem", color: "var(--text-secondary)", margin: "2px 0 6px" }}>
                      Akun: {acc.username} | Sandi: EximDemo2026!
                    </div>
                    <p style={{ margin: "0 0 10px", fontSize: "0.84rem" }}>{acc.desc}</p>
                    <button
                      type="button"
                      className="btn"
                      disabled={loginBusy}
                      onClick={() => {
                        setUsername(acc.username);
                        setPassword("EximDemo2026!");
                        void performLogin(acc.username, "EximDemo2026!");
                      }}
                    >
                      Masuk sebagai {acc.username}
                    </button>
                  </div>
                ))}
              </div>
            </section>
          </div>
        ) : (
          <>
            {activePage === "dokumen" && <DocumentsPage token={token} user={user} />}
            {activePage === "chat" && <ChatPage token={token} />}
            {activePage === "evaluasi" && allowedPages.includes("evaluasi") && <EvaluationPage token={token} />}
            {activePage === "sizing" && allowedPages.includes("sizing") && <SizingPage token={token} />}
          </>
        )}
      </main>

      <footer
        style={{
          borderTop: "1px solid var(--border-color)",
          padding: "14px 16px",
          fontSize: "0.82rem",
          color: "var(--text-secondary)",
          textAlign: "center",
        }}
      >
        DocIntel Lokal: Ekstraksi Dokumen, Pencarian Hybrid Terikat RLS, dan Evaluasi Kapasitas On-Premise (127.0.0.1).
      </footer>
    </div>
  );
}
