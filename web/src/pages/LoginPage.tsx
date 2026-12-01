import { FormEvent, useState } from "react";
import { SystemSettings } from "../components/SystemSettings";

interface Props {
  busy: boolean;
  error: string | null;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onLogin: (username: string, password: string) => void;
}

const DEMO_PASSWORD = "EximDemo2026!";

const DEMO_USERNAME = "admin";

const PROMISES = [
  { title: "Unggah apa saja", text: "PDF, foto, hasil pindai, Word, dan Excel." },
  { title: "Data siap pakai", text: "Setiap nilai menunjuk ke tempatnya di halaman, lalu bisa diekspor ke JSON, CSV, atau Excel." },
  { title: "Tidak menebak", text: "Nilai yang meragukan diserahkan ke petugas untuk dicek." },
];

export function LoginPage({ busy, error, theme, onToggleTheme, onLogin }: Props) {
  const [username, setUsername] = useState(DEMO_USERNAME);
  const [password, setPassword] = useState(DEMO_PASSWORD);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    onLogin(username, password);
  }

  return (
    <div className="login">
      <section className="login-pitch" aria-labelledby="login-title">
        <span className="brand brand-on-dark">
          <span className="brand-mark" aria-hidden="true" />
          DocIntel
        </span>
        <h1 id="login-title" className="login-title">
          Ambil data dari dokumen hasil pindai, tanpa keluar dari komputer ini.
        </h1>
        <ul className="login-promises">
          {PROMISES.map((p) => (
            <li key={p.title}>
              <strong>{p.title}</strong>
              <span>{p.text}</span>
            </li>
          ))}
        </ul>
        <p className="login-private">Berjalan sepenuhnya di jaringan internal. Tidak ada data yang dikirim ke internet.</p>
      </section>

      <main id="main-content" className="login-side">
        <div className="login-side-head">
          <h2 className="login-side-title">Masuk</h2>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onToggleTheme}>
            {theme === "light" ? "Mode gelap" : "Mode terang"}
          </button>
        </div>

        <form onSubmit={handleSubmit} className="login-form">
          <div className="field-group">
            <label htmlFor="login-username" className="field-label">
              Nama pengguna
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
              Kata sandi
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
          <button type="submit" className="btn btn-primary" data-quick-login={DEMO_USERNAME} disabled={busy}>
            {busy ? "Memeriksa..." : "Masuk"}
          </button>
          <p className="login-note">Akun contoh sudah terisi. Satu akun ini membuka semua halaman, termasuk mengecek dan membetulkan hasil baca.</p>
        </form>

        {error && (
          <div className="state-box state-error" role="alert">
            {error}
          </div>
        )}

        <SystemSettings />
      </main>
    </div>
  );
}
