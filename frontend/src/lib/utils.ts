import { clsx, type ClassValue } from "clsx";
import type { TFunction } from "i18next";
import { twMerge } from "tailwind-merge";
import { SUPPORTED_LANGUAGES, type UiLanguage } from "@/i18n";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatCurrencyPaise(
  paise: number,
  _uiLang: UiLanguage = "en"
): string {
  const numericPaise = Number.isFinite(paise) ? Math.trunc(paise) : 0;
  const absPaise = Math.abs(numericPaise);
  const hasRemainder = absPaise % 100 !== 0;
  const rupees = numericPaise / 100;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: hasRemainder ? 2 : 0,
    maximumFractionDigits: 2,
  }).format(rupees);
}

export function formatUtcTimestamp(
  utcStr: string,
  uiLang: UiLanguage = "en"
): string {
  if (!utcStr) return "—";
  const iso = utcStr.includes("T") ? utcStr : `${utcStr.replace(" ", "T")}Z`;
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return utcStr;
  const locale =
    SUPPORTED_LANGUAGES.find((l) => l.code === uiLang)?.intlLocale ?? "en-IN";
  return parsed.toLocaleString(locale, {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatDuration(seconds: number): string {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function localizeBackendMessage(raw: string, t: TFunction): string {
  const msg = (raw || "").trim();
  if (!msg) return t("errors.saveFailed");
  const lower = msg.toLowerCase();
  if (lower.includes("duplicate confirmation prevented")) {
    return t("errors.duplicateBatch");
  }
  if (lower.includes("select at least one transaction")) {
    return t("errors.selectOneRow");
  }
  if (lower.includes("customer name is missing")) {
    return t("errors.rowMissingCustomer");
  }
  if (lower.includes("no positive reference balance")) {
    return t("errors.rowNoBaseForFraction");
  }
  if (lower.includes("flagged this entry as uncertain")) {
    return t("errors.rowNeedsReview");
  }
  if (lower.includes("amount must be greater than zero") || lower.includes("invalid amount") || lower.includes("amount is required")) {
    return t("errors.rowInvalidAmount");
  }
  if (lower.includes("transcription failed") || lower.includes("speech recognition failed")) {
    return t("errors.transcriptionFailed");
  }
  if (lower.includes("extraction failed")) {
    return t("errors.extractionFailed");
  }
  return msg;
}
