import { Globe } from "lucide-react";
import { setLanguage, t, useLanguage } from "../i18n";
import "../styles/language.css";

export function LanguageSwitch({ compact = false }: { compact?: boolean }) {
  const active = useLanguage();
  return (
    <div className="language-switch" role="group" aria-label={t("Language")}>
      {!compact && <span><Globe size={16} aria-hidden="true" />{t("Language")}</span>}
      <div className="language-options">
        {(["en", "id"] as const).map(lang => {
          const name = lang === "en" ? "English" : "Bahasa Indonesia";
          return (
            <button key={lang} type="button" lang={lang} title={name} aria-label={name}
              aria-pressed={active === lang} onClick={() => setLanguage(lang)}>
              {lang.toUpperCase()}
            </button>
          );
        })}
      </div>
    </div>
  );
}
