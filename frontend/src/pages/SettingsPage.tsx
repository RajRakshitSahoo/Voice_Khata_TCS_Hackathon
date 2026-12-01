import React, { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { CheckCircle2, Save, Server } from "lucide-react";
import { SUPPORTED_LANGUAGES, type UiLanguage } from "@/i18n";
import {
  api,
  type HealthResponse,
  type LanguageOption,
  type ShopSettings,
} from "@/lib/api";
import { localizeBackendMessage } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";

interface SettingsPageProps {
  settings: ShopSettings;
  uiLanguage: UiLanguage;
  health: HealthResponse | null;
  onSettingsUpdated: (updated: ShopSettings) => void;
}

export function SettingsPage({
  settings,
  uiLanguage,
  health,
  onSettingsUpdated,
}: SettingsPageProps) {
  const { t } = useTranslation();
  const [form, setForm] = useState<ShopSettings>({
    ...settings,
    ui_language: settings.ui_language ?? uiLanguage,
  });
  const [saving, setSaving] = useState(false);
  const [savedBanner, setSavedBanner] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    setForm({
      ...settings,
      ui_language: settings.ui_language ?? uiLanguage,
    });
  }, [settings, uiLanguage]);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setSavedBanner(false);
    setSaving(true);
    try {
      const updated = await api.updateSettings(form);
      onSettingsUpdated(updated);
      setSavedBanner(true);
    } catch (err) {
      const raw = err instanceof Error ? err.message : "";
      setErrorMsg(
        raw ? localizeBackendMessage(raw, t) : t("errors.settingsSaveFailed")
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1.2fr_0.9fr]">
      <Card>
        <CardHeader className="border-b border-[#ECEAE0]">
          <CardTitle className="text-lg">{t("settings.profileTitle")}</CardTitle>
          <CardDescription>{t("settings.profileSub")}</CardDescription>
        </CardHeader>
        <CardContent className="pt-5">
          <form onSubmit={handleSave} className="space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor="set-shop-name"
                className="text-xs font-semibold tracking-wide text-[#5E6862]"
              >
                {t("settings.shopNameLabel")}
              </label>
              <Input
                id="set-shop-name"
                value={form.shop_name}
                onChange={(e) =>
                  setForm({ ...form, shop_name: e.target.value })
                }
                required
              />
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label
                  htmlFor="set-owner"
                  className="text-xs font-semibold tracking-wide text-[#5E6862]"
                >
                  {t("settings.ownerLabel")}
                </label>
                <Input
                  id="set-owner"
                  value={form.owner_name}
                  onChange={(e) =>
                    setForm({ ...form, owner_name: e.target.value })
                  }
                />
              </div>
              <div className="space-y-1.5">
                <label
                  htmlFor="set-loc"
                  className="text-xs font-semibold tracking-wide text-[#5E6862]"
                >
                  {t("settings.locationLabel")}
                </label>
                <Input
                  id="set-loc"
                  value={form.location}
                  onChange={(e) =>
                    setForm({ ...form, location: e.target.value })
                  }
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label
                  htmlFor="set-ui-lang"
                  className="text-xs font-semibold tracking-wide text-[#5E6862]"
                >
                  {t("settings.uiLanguageLabel")}
                </label>
                <select
                  id="set-ui-lang"
                  value={form.ui_language ?? uiLanguage}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      ui_language: e.target.value as UiLanguage,
                    })
                  }
                  className="h-10 w-full rounded-lg border border-[#D5D1C3] bg-white px-3 text-sm text-[#282E2B] focus:border-[#39785B] focus:outline-none"
                >
                  {SUPPORTED_LANGUAGES.map((l) => (
                    <option key={l.code} value={l.code}>
                      {l.nativeLabel}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="set-lang"
                  className="text-xs font-semibold tracking-wide text-[#5E6862]"
                >
                  {t("settings.voiceLanguageLabel")}
                </label>
                <select
                  id="set-lang"
                  value={form.default_language}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      default_language: e.target.value as LanguageOption,
                    })
                  }
                  className="h-10 w-full rounded-lg border border-[#D5D1C3] bg-white px-3 text-sm text-[#282E2B] focus:border-[#39785B] focus:outline-none"
                >
                  <option value="Auto">{t("voice.langAuto")}</option>
                  <option value="Hindi">{t("voice.langHindi")}</option>
                  <option value="Bengali">{t("voice.langBengali")}</option>
                  <option value="English">{t("voice.langEnglish")}</option>
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 rounded-xl border border-[#E2DFD2] bg-[#FAF9F5] p-4">
              <div className="space-y-2 sm:col-span-2">
                <label className="flex items-center gap-2 text-sm font-semibold text-[#173D32] cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(form.gst_registered)}
                    onChange={(e) =>
                      setForm({ ...form, gst_registered: e.target.checked })
                    }
                    className="h-4 w-4 accent-[#173D32]"
                  />
                  Shop is GST Registered (enable GST Sale Invoices)
                </label>
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-[#5E6862]">
                  GSTIN (if registered)
                </label>
                <Input
                  value={form.gstin ?? ""}
                  onChange={(e) =>
                    setForm({ ...form, gstin: e.target.value.toUpperCase() })
                  }
                  placeholder="e.g. 21ABCDE1234F1Z5"
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-[#5E6862]">
                  Shop State
                </label>
                <Input
                  value={form.state_name ?? "Odisha"}
                  onChange={(e) =>
                    setForm({ ...form, state_name: e.target.value })
                  }
                />
              </div>
              <div className="sm:col-span-2">
                <label className="flex items-center gap-2 text-xs font-medium text-[#4E5752] cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(form.allow_negative_stock)}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        allow_negative_stock: e.target.checked,
                      })
                    }
                    className="h-4 w-4 accent-[#173D32]"
                  />
                  Allow Negative Stock on Sale Invoices (off by default for safety)
                </label>
              </div>
            </div>

            {errorMsg && (
              <div className="rounded-lg border border-[#DC2626]/30 bg-[#FEF2F2] px-3 py-2 text-xs text-[#991B1B]">
                {errorMsg}
              </div>
            )}

            {savedBanner && (
              <div className="flex items-center gap-2 rounded-lg border border-[#39785B]/35 bg-[#ECFDF5] px-3 py-2 text-xs font-semibold text-[#173D32]">
                <CheckCircle2 className="h-4 w-4 text-[#39785B]" />
                {t("settings.savedBanner")}
              </div>
            )}

            <div className="flex justify-end pt-2">
              <Button type="submit" disabled={saving}>
                <Save className="h-4 w-4" />
                {saving ? t("settings.saving") : t("settings.saveBtn")}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Card className="h-fit">
        <CardHeader className="border-b border-[#ECEAE0]">
          <CardTitle className="flex items-center gap-2 text-base">
            <Server className="h-4 w-4 text-[#39785B]" />
            {t("settings.servicesTitle")}
          </CardTitle>
          <CardDescription>{t("settings.servicesSub")}</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 pt-5 text-sm">
          <div className="flex items-center justify-between gap-2 rounded-lg border border-[#ECEAE0] bg-[#FAF9F5] px-3.5 py-2.5">
            <div>
              <div className="font-semibold text-[#173D32]">
                {t("settings.liveSttTitle")}
              </div>
              <div className="text-xs text-[#5E6862]">
                Google Gemini Live ({health?.live_stt_model ?? "gemini-3.5-transcribe-live"} •{" "}
                {health?.live_audio_format ?? "audio/pcm;rate=16000"})
              </div>
            </div>
            <Badge variant={health?.gemini_ready ? "success" : "amber"}>
              {health?.gemini_ready ? t("settings.ready") : t("settings.keyMissing")}
            </Badge>
          </div>

          <div className="flex items-center justify-between gap-2 rounded-lg border border-[#ECEAE0] bg-[#FAF9F5] px-3.5 py-2.5">
            <div>
              <div className="font-semibold text-[#173D32]">
                {t("settings.clipSttTitle")}
              </div>
              <div className="text-xs text-[#5E6862]">
                Sarvam AI ({health?.stt_model ?? "saaras:v4"})
              </div>
            </div>
            <Badge variant={health?.sarvam_ready ? "success" : "amber"}>
              {health?.sarvam_ready ? t("settings.ready") : t("settings.keyMissing")}
            </Badge>
          </div>

          <div className="flex items-center justify-between gap-2 rounded-lg border border-[#ECEAE0] bg-[#FAF9F5] px-3.5 py-2.5">
            <div>
              <div className="font-semibold text-[#173D32]">
                {t("settings.extractTitle")}
              </div>
              <div className="text-xs text-[#5E6862]">
                Google Gemini ({health?.extraction_model ?? "gemini-3.5-flash-lite"})
              </div>
            </div>
            <Badge variant={health?.gemini_ready ? "success" : "amber"}>
              {health?.gemini_ready ? t("settings.ready") : t("settings.keyMissing")}
            </Badge>
          </div>

          <div className="flex items-center justify-between gap-2 rounded-lg border border-[#ECEAE0] bg-[#FAF9F5] px-3.5 py-2.5">
            <div>
              <div className="font-semibold text-[#173D32]">
                {t("settings.ledgerTitle")}
              </div>
              <div className="text-xs text-[#5E6862]">
                {t("settings.ledgerSub")}
              </div>
            </div>
            <Badge variant="success">{t("settings.active")}</Badge>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
