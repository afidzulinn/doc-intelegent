import { useSyncExternalStore } from "react";
import { indonesian } from "./id";

type Language = "en" | "id";
const preference = "docintel_language";

function initialLanguage(): Language {
  try {
    return localStorage.getItem(preference) === "en" ? "en" : "id";
  } catch {
    return "id";
  }
}

let language = initialLanguage();
if (typeof document !== "undefined") document.documentElement.lang = language;

const listeners = new Set<() => void>();
function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function useLanguage() {
  return useSyncExternalStore(subscribe, () => language);
}

export function setLanguage(next: Language) {
  if (next === language) return;
  language = next;
  document.documentElement.lang = next;
  try {
    localStorage.setItem(preference, next);
  } catch {
    // Private browsing can disable storage. The current tab still works.
  }
  listeners.forEach(listener => listener());
}

export function locale() {
  return language === "id" ? "id-ID" : "en-US";
}

export function decimal(value: number, digits: number) {
  return value.toLocaleString(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

// English copy is the fallback. Interpolate after translation so document data stays verbatim.
export function t(message: string, ...values: (string | number | boolean | null | undefined)[]): string {
  const template = language === "id" && Object.hasOwn(indonesian, message) ? indonesian[message] : message;
  if (!values.length) return template;
  return template.replace(/\{(\d+)\}/g, (_, index) => String(values[Number(index)] ?? ""));
}

// Indonesian uses the same noun after any number.
export function unit(count: number, plural: string): string {
  return language === "en" && count === 1 ? plural.replace(/s$/, "") : t(plural);
}

export function translatedLabel(label: string | undefined): string | undefined {
  return label === undefined ? undefined : t(label);
}
