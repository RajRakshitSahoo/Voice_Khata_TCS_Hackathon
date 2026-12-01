import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { AlertTriangle, RefreshCw } from "lucide-react";
import {
  getStoredUiLanguage,
  isSupportedUiLanguage,
  persistUiLanguage,
  UI_LANGUAGE_STORAGE_KEY,
  type UiLanguage,
} from "@/i18n";
import {
  api,
  type CustomerSummary,
  type DashboardData,
  type HealthResponse,
  type LanguageOption,
  type ShopSettings,
} from "@/lib/api";
import { localizeBackendMessage } from "@/lib/utils";
import { LayoutShell, type NavSection } from "@/components/LayoutShell";
import { Button } from "@/components/ui/button";
import { CustomersPage } from "@/pages/CustomersPage";
import { AnalyticsPage } from "@/pages/AnalyticsPage";
import { BillingPage } from "@/pages/BillingPage";
import { CashbookPage } from "@/pages/CashbookPage";
import { InventoryPage } from "@/pages/InventoryPage";
import { OverviewPage } from "@/pages/OverviewPage";
import { RemindersPage } from "@/pages/RemindersPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { SuppliersPage } from "@/pages/SuppliersPage";
import { TransactionsPage } from "@/pages/TransactionsPage";
import { VoiceEntryPage } from "@/pages/VoiceEntryPage";

const INITIAL_SETTINGS: ShopSettings = {
  shop_name: "Gupta Kirana & General Store",
  owner_name: "Rajesh Gupta",
  location: "Main Bazaar",
  default_language: "Auto",
  ui_language: "en",
};

export function App() {
  const { t, i18n } = useTranslation();
  const [uiLanguage, setUiLanguage] = useState<UiLanguage>(() =>
    getStoredUiLanguage()
  );
  const [section, setSection] = useState<NavSection>("overview");
  const [voiceLanguage, setVoiceLanguage] = useState<LanguageOption>("Auto");
  const [settings, setSettings] = useState<ShopSettings>(INITIAL_SETTINGS);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);
  const [customers, setCustomers] = useState<CustomerSummary[]>([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState<number | null>(
    null
  );
  const [reminderCustomerId, setReminderCustomerId] = useState<number | null>(
    null
  );
  const [refreshToken, setRefreshToken] = useState(0);
  const [loadError, setLoadError] = useState<string | null>(null);

  const applyUiLanguage = useCallback(
    async (nextLang: UiLanguage, persistBackend: boolean) => {
      setUiLanguage(nextLang);
      persistUiLanguage(nextLang);
      await i18n.changeLanguage(nextLang);
      if (persistBackend) {
        setSettings((prev) => {
          const updated = { ...prev, ui_language: nextLang };
          api.updateSettings(updated).catch(() => undefined);
          return updated;
        });
      }
    },
    [i18n]
  );

  const loadAllData = useCallback(
    async (initialSync = false) => {
      setLoadError(null);
      try {
        const [h, s, d, c] = await Promise.all([
          api.health(),
          api.getSettings(),
          api.dashboard(),
          api.listCustomers(),
        ]);
        setHealth(h);
        setSettings(s);
        if (initialSync) {
          setVoiceLanguage(s.default_language);
          const hasLocal = Boolean(
            window.localStorage.getItem(UI_LANGUAGE_STORAGE_KEY)
          );
          if (!hasLocal && isSupportedUiLanguage(s.ui_language)) {
            await applyUiLanguage(s.ui_language, false);
          }
        }
        setDashboard(d);
        setCustomers(c.customers);
      } catch (err) {
        const raw = err instanceof Error ? err.message : "";
        setLoadError(
          raw ? localizeBackendMessage(raw, t) : t("errors.backendUnreachable")
        );
      }
    },
    [applyUiLanguage, t]
  );

  useEffect(() => {
    loadAllData(true);
  }, [loadAllData]);

  function triggerRefresh() {
    setRefreshToken((prev) => prev + 1);
    loadAllData(false);
  }

  function openCustomerLedger(customerId: number) {
    setSelectedCustomerId(customerId);
    setSection("customers");
  }

  function openReminderForCustomer(customerId: number) {
    setReminderCustomerId(customerId);
    setSection("reminders");
  }

  return (
    <LayoutShell
      activeSection={section}
      onNavigate={setSection}
      settings={settings}
      uiLanguage={uiLanguage}
      onUiLanguageChange={(lang) => applyUiLanguage(lang, true)}
      health={health}
      notifications={dashboard?.notifications ?? []}
      customers={customers}
      onSelectCustomerFromSearch={openCustomerLedger}
    >
      {loadError && (
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#DC2626]/30 bg-[#FEF2F2] px-4 py-3 text-sm text-[#991B1B]">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{loadError}</span>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => loadAllData(false)}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            {t("errors.retry")}
          </Button>
        </div>
      )}

      {section === "overview" && (
        <OverviewPage
          dashboard={dashboard}
          uiLanguage={uiLanguage}
          voiceLanguage={voiceLanguage}
          onVoiceLanguageChange={setVoiceLanguage}
          sarvamReady={Boolean(health?.sarvam_ready)}
          geminiReady={Boolean(health?.gemini_ready)}
          onRefresh={triggerRefresh}
          onOpenCustomer={openCustomerLedger}
          onOpenReminder={openReminderForCustomer}
          onViewAllTransactions={() => setSection("transactions")}
          onViewAllCustomers={() => setSection("customers")}
        />
      )}

      {section === "voice" && (
        <VoiceEntryPage
          uiLanguage={uiLanguage}
          voiceLanguage={voiceLanguage}
          onVoiceLanguageChange={setVoiceLanguage}
          sarvamReady={Boolean(health?.sarvam_ready)}
          geminiReady={Boolean(health?.gemini_ready)}
          onTransactionsSaved={triggerRefresh}
        />
      )}

      {section === "customers" && (
        <CustomersPage
          customers={customers}
          uiLanguage={uiLanguage}
          selectedCustomerId={selectedCustomerId}
          onSelectCustomer={setSelectedCustomerId}
          onRefresh={triggerRefresh}
          onGenerateReminder={openReminderForCustomer}
        />
      )}

      {section === "suppliers" && (
        <SuppliersPage uiLanguage={uiLanguage} onDataChanged={triggerRefresh} />
      )}

      {section === "inventory" && (
        <InventoryPage uiLanguage={uiLanguage} onDataChanged={triggerRefresh} />
      )}

      {section === "billing" && (
        <BillingPage
          uiLanguage={uiLanguage}
          settings={settings}
          customers={customers}
          onDataChanged={triggerRefresh}
        />
      )}

      {section === "cashbook" && (
        <CashbookPage uiLanguage={uiLanguage} onDataChanged={triggerRefresh} />
      )}

      {section === "analytics" && <AnalyticsPage uiLanguage={uiLanguage} />}

      {section === "transactions" && (
        <TransactionsPage
          customers={customers}
          uiLanguage={uiLanguage}
          refreshToken={refreshToken}
          onOpenCustomer={openCustomerLedger}
        />
      )}

      {section === "reminders" && (
        <RemindersPage
          customers={customers}
          uiLanguage={uiLanguage}
          initialCustomerId={reminderCustomerId}
        />
      )}

      {section === "settings" && (
        <SettingsPage
          settings={settings}
          uiLanguage={uiLanguage}
          health={health}
          onSettingsUpdated={(updated) => {
            setSettings(updated);
            setVoiceLanguage(updated.default_language);
            if (isSupportedUiLanguage(updated.ui_language)) {
              applyUiLanguage(updated.ui_language, false);
            }
          }}
        />
      )}
    </LayoutShell>
  );
}

export default App;
