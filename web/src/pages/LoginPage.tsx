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
  { title: "Upload any format", text: "PDF, photos, scanned pages, Word, and Excel." },
  { title: "Ready-to-use data", text: "Every extracted value links back to its page location and exports to JSON or CSV." },
  { title: "Never guesses", text: "Uncertain values are routed to the officer review desk instead of passing silently." },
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
          Extract structured data from scanned documents, completely offline on this machine.
        </h1>
        <ul className="login-promises">
          {PROMISES.map((p) => (
            <li key={p.title}>
              <strong>{p.title}</strong>
              <span>{p.text}</span>
            </li>
          ))}
        </ul>
        <p className="login-private">Runs completely inside your internal network. No data is ever sent to the internet.</p>
      </section>

      <main id="main-content" className="login-side">
        <div className="login-side-head">
          <h2 className="login-side-title">Sign In</h2>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onToggleTheme}>
            {theme === "light" ? "Dark mode" : "Light mode"}
          </button>
        </div>

        <form onSubmit={handleSubmit} className="login-form">
          <div className="field-group">
            <label htmlFor="login-username" className="field-label">
              Username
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
              Password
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
            {busy ? "Signing in..." : "Sign In"}
          </button>
          <p className="login-note">Demo credentials are pre-filled. This account has access to all pages, including officer review and model releases.</p>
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
