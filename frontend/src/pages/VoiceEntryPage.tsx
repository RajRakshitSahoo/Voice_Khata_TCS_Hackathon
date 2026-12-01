import { useTranslation } from "react-i18next";
import { Languages, ShieldCheck } from "lucide-react";
import type { UiLanguage } from "@/i18n";
import { type LanguageOption } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { VoiceRecorderPanel } from "@/components/VoiceRecorderPanel";

interface VoiceEntryPageProps {
  uiLanguage: UiLanguage;
  voiceLanguage: LanguageOption;
  onVoiceLanguageChange: (lang: LanguageOption) => void;
  sarvamReady: boolean;
  geminiReady: boolean;
  onTransactionsSaved: () => void;
}

export function VoiceEntryPage({
  uiLanguage,
  voiceLanguage,
  onVoiceLanguageChange,
  sarvamReady,
  geminiReady,
  onTransactionsSaved,
}: VoiceEntryPageProps) {
  const { t } = useTranslation();

  return (
    <div className="space-y-6">
      <VoiceRecorderPanel
        uiLanguage={uiLanguage}
        voiceLanguage={voiceLanguage}
        onVoiceLanguageChange={onVoiceLanguageChange}
        sarvamReady={sarvamReady}
        geminiReady={geminiReady}
        onTransactionsSaved={onTransactionsSaved}
      />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <CardContent className="flex items-start gap-3 p-5">
            <Languages className="mt-0.5 h-5 w-5 shrink-0 text-[#39785B]" />
            <div className="space-y-1.5 text-sm text-[#4E5752]">
              <div className="font-heading text-base font-bold text-[#173D32]">
                {t("voice.examplesTitle")}
              </div>
              <p>{t("voice.exampleEn")}</p>
              <p>{t("voice.exampleHi")}</p>
              <p>{t("voice.exampleBn")}</p>
              <p>{t("voice.exampleCode")}</p>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="flex items-start gap-3 p-5">
            <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-[#173D32]" />
            <div className="space-y-1.5 text-sm text-[#4E5752]">
              <div className="font-heading text-base font-bold text-[#173D32]">
                {t("voice.safeguardsTitle")}
              </div>
              <p>{t("voice.safeguard1")}</p>
              <p>{t("voice.safeguard2")}</p>
              <p>{t("voice.safeguard3")}</p>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
