import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import bn from "./locales/bn.json";
import en from "./locales/en.json";
import hi from "./locales/hi.json";

export type UiLanguage = "en" | "hi" | "bn";

export const UI_LANGUAGE_STORAGE_KEY = "voice_khata_ui_lang";

/**
 * Extensible language registry — adding Odia ("or") or another Indian language
 * only requires adding a locale JSON file and appending an entry here.
 */
export const SUPPORTED_LANGUAGES: Array<{
  code: UiLanguage;
  nativeLabel: string;
  englishName: string;
  intlLocale: string;
}> = [
  { code: "en", nativeLabel: "English", englishName: "English", intlLocale: "en-IN" },
  { code: "hi", nativeLabel: "हिंदी", englishName: "Hindi", intlLocale: "hi-IN" },
  { code: "bn", nativeLabel: "বাংলা", englishName: "Bengali", intlLocale: "bn-IN" },
];

export function isSupportedUiLanguage(val: unknown): val is UiLanguage {
  return val === "en" || val === "hi" || val === "bn";
}

export function getStoredUiLanguage(): UiLanguage {
  try {
    const saved = window.localStorage.getItem(UI_LANGUAGE_STORAGE_KEY);
    if (isSupportedUiLanguage(saved)) return saved;
  } catch {
    // Ignore storage errors
  }
  return "en";
}

export function applyDocumentLanguageAttributes(lang: UiLanguage): void {
  if (typeof document === "undefined") return;
  document.documentElement.lang = lang;
  document.body.dataset.lang = lang;
}

export function persistUiLanguage(lang: UiLanguage): void {
  try {
    window.localStorage.setItem(UI_LANGUAGE_STORAGE_KEY, lang);
  } catch {
    // Ignore storage errors
  }
  applyDocumentLanguageAttributes(lang);
}

const initialLanguage = getStoredUiLanguage();
applyDocumentLanguageAttributes(initialLanguage);

i18n.use(initReactI18next).init({
  resources: {
    en: { translation: en },
    hi: { translation: hi },
    bn: { translation: bn },
  },
  lng: initialLanguage,
  fallbackLng: "en",
  interpolation: {
    escapeValue: false,
  },
});

export default i18n;
