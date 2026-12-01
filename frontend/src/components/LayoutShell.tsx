import React, { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  BarChart3,
  Bell,
  BookOpen,
  Globe,
  History,
  LayoutDashboard,
  Menu,
  MessageSquareText,
  Mic,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
  ReceiptText,
  Search,
  Settings,
  Truck,
  Users,
  Wallet,
  X,
} from "lucide-react";
import { SUPPORTED_LANGUAGES, type UiLanguage } from "@/i18n";
import {
  type CustomerSummary,
  type HealthResponse,
  type NotificationItem,
  type ShopSettings,
} from "@/lib/api";
import { cn, formatCurrencyPaise } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";

export type NavSection =
  | "overview"
  | "voice"
  | "customers"
  | "suppliers"
  | "transactions"
  | "inventory"
  | "billing"
  | "cashbook"
  | "reminders"
  | "analytics"
  | "settings";

const NAV_ITEMS: Array<{
  id: NavSection;
  labelKey: string;
  sublabelKey: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { id: "overview", labelKey: "nav.overview", sublabelKey: "nav.overviewSub", icon: LayoutDashboard },
  { id: "voice", labelKey: "nav.voice", sublabelKey: "nav.voiceSub", icon: Mic },
  { id: "customers", labelKey: "nav.customers", sublabelKey: "nav.customersSub", icon: Users },
  { id: "suppliers", labelKey: "nav.suppliers", sublabelKey: "nav.suppliersSub", icon: Truck },
  { id: "transactions", labelKey: "nav.transactions", sublabelKey: "nav.transactionsSub", icon: History },
  { id: "inventory", labelKey: "nav.inventory", sublabelKey: "nav.inventorySub", icon: Package },
  { id: "billing", labelKey: "nav.billing", sublabelKey: "nav.billingSub", icon: ReceiptText },
  { id: "cashbook", labelKey: "nav.cashbook", sublabelKey: "nav.cashbookSub", icon: Wallet },
  { id: "reminders", labelKey: "nav.reminders", sublabelKey: "nav.remindersSub", icon: MessageSquareText },
  { id: "analytics", labelKey: "nav.analytics", sublabelKey: "nav.analyticsSub", icon: BarChart3 },
  { id: "settings", labelKey: "nav.settings", sublabelKey: "nav.settingsSub", icon: Settings },
];

interface LayoutShellProps {
  activeSection: NavSection;
  onNavigate: (section: NavSection) => void;
  settings: ShopSettings;
  uiLanguage: UiLanguage;
  onUiLanguageChange: (lang: UiLanguage) => void;
  health: HealthResponse | null;
  notifications: NotificationItem[];
  customers: CustomerSummary[];
  onSelectCustomerFromSearch: (customerId: number) => void;
  children: React.ReactNode;
}

export function LayoutShell({
  activeSection,
  onNavigate,
  settings,
  uiLanguage,
  onUiLanguageChange,
  health,
  notifications,
  customers,
  onSelectCustomerFromSearch,
  children,
}: LayoutShellProps) {
  const { t } = useTranslation();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("voice_khata_sidebar_collapsed") === "true";
    } catch {
      return false;
    }
  });
  const [searchTerm, setSearchTerm] = useState("");
  const [searchFocused, setSearchFocused] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);

  const notifRef = useRef<HTMLDivElement>(null);
  const profileRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handleOutside(e: MouseEvent) {
      if (notifRef.current && !notifRef.current.contains(e.target as Node)) {
        setNotifOpen(false);
      }
      if (profileRef.current && !profileRef.current.contains(e.target as Node)) {
        setProfileOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  const filteredCustomers = searchTerm.trim()
    ? customers
        .filter((c) =>
          c.name.toLowerCase().includes(searchTerm.trim().toLowerCase())
        )
        .slice(0, 6)
    : [];

  const initials =
    settings.owner_name
      .split(" ")
      .filter(Boolean)
      .slice(0, 2)
      .map((p) => p[0]?.toUpperCase() ?? "")
      .join("") || "VK";

  function formatNotif(n: NotificationItem): { title: string; message: string } {
    if (n.key) {
      const rawParams = n.params ?? {};
      const formattedParams = { ...rawParams };
      // Keep amounts consistent across display locales
      return {
        title: t(`notifications.${n.key}_title`, formattedParams),
        message: t(`notifications.${n.key}_msg`, formattedParams),
      };
    }
    return { title: n.title, message: n.message };
  }

  function toggleSidebarCollapse() {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem("voice_khata_sidebar_collapsed", String(next));
      } catch {
        // Ignore storage errors
      }
      return next;
    });
  }

  function renderSidebarContent(collapsed: boolean, isMobile = false) {
    return (
      <div className="flex h-full flex-col justify-between bg-[#173D32] text-white">
        <div>
          <div
            className={cn(
              "flex items-center border-b border-white/10 py-5",
              collapsed ? "flex-col gap-2.5 px-2" : "justify-between gap-2 px-4"
            )}
          >
            <div className="flex min-w-0 items-center gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#D9A65A] text-[#173D32] shadow-xs">
                <BookOpen className="h-5 w-5 stroke-[2.2]" />
              </div>
              {!collapsed && (
                <div className="min-w-0">
                  <div className="font-heading text-lg font-extrabold text-white">
                    {t("brand.name")}
                  </div>
                  <div className="truncate text-xs font-medium text-[#CBE0D6]">
                    {t("brand.tagline")}
                  </div>
                </div>
              )}
            </div>
            {!isMobile && (
              <button
                type="button"
                onClick={toggleSidebarCollapse}
                title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
                aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
                className="hidden lg:inline-flex rounded-lg p-1.5 text-[#CBE0D6] hover:bg-white/10 hover:text-white transition-colors cursor-pointer"
              >
                {collapsed ? (
                  <PanelLeftOpen className="h-4 w-4" />
                ) : (
                  <PanelLeftClose className="h-4 w-4" />
                )}
              </button>
            )}
          </div>

          <nav
            className={cn(
              "max-h-[calc(100vh-225px)] space-y-1 overflow-y-auto py-3",
              collapsed ? "px-2" : "px-3"
            )}
            aria-label="Primary Navigation"
          >
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = activeSection === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  title={collapsed ? t(item.labelKey) : undefined}
                  aria-label={t(item.labelKey)}
                  onClick={() => {
                    onNavigate(item.id);
                    setMobileMenuOpen(false);
                  }}
                  className={cn(
                    "flex w-full items-center rounded-lg py-2.5 transition-colors cursor-pointer",
                    collapsed ? "justify-center px-2" : "gap-3 px-3.5 text-left",
                    active
                      ? "bg-[#235445] text-white ring-1 ring-[#D9A65A]/45"
                      : "text-[#D4E5DD] hover:bg-white/8 hover:text-white"
                  )}
                >
                  <Icon
                    className={cn(
                      "h-4 w-4 shrink-0",
                      active ? "text-[#D9A65A]" : "text-[#9DC2B2]"
                    )}
                  />
                  {!collapsed && (
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-semibold leading-snug">
                        {t(item.labelKey)}
                      </div>
                      <div className="text-xs text-[#A8C6B8] leading-snug">
                        {t(item.sublabelKey)}
                      </div>
                    </div>
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        <div className={cn("border-t border-white/10 py-4", collapsed ? "px-2" : "px-4")}>
          {collapsed ? (
            <div
              className="flex flex-col items-center gap-2 rounded-lg bg-black/20 py-2.5"
              title={t("systemStatus.title")}
            >
              <span
                className={cn(
                  "h-2.5 w-2.5 rounded-full",
                  health?.gemini_ready ? "bg-[#4ADE80]" : "bg-[#D9A65A]"
                )}
                title={`${t("systemStatus.geminiLive")}: ${
                  health?.gemini_ready ? t("systemStatus.connected") : t("systemStatus.keyMissing")
                }`}
              />
              <span
                className={cn(
                  "h-2.5 w-2.5 rounded-full",
                  health?.sarvam_ready ? "bg-[#4ADE80]" : "bg-[#D9A65A]"
                )}
                title={`${t("systemStatus.sarvamStt")}: ${
                  health?.sarvam_ready ? t("systemStatus.connected") : t("systemStatus.keyMissing")
                }`}
              />
              <span
                className={cn(
                  "h-2.5 w-2.5 rounded-full",
                  health?.gemini_ready ? "bg-[#4ADE80]" : "bg-[#D9A65A]"
                )}
                title={`${t("systemStatus.geminiExtract")}: ${
                  health?.gemini_ready ? t("systemStatus.connected") : t("systemStatus.keyMissing")
                }`}
              />
            </div>
          ) : (
            <div className="rounded-lg bg-black/20 px-3 py-2.5 text-xs">
              <div className="mb-1.5 font-semibold uppercase tracking-wider text-[11px] text-[#A8C6B8]">
                {t("systemStatus.title")}
              </div>
              <div className="flex items-center justify-between gap-2 py-0.5">
                <span className="text-[#D4E5DD]">{t("systemStatus.geminiLive")}</span>
                <span
                  className={cn(
                    "h-2.5 w-2.5 shrink-0 rounded-full",
                    health?.gemini_ready ? "bg-[#4ADE80]" : "bg-[#D9A65A]"
                  )}
                  title={
                    health?.gemini_ready
                      ? t("systemStatus.connected")
                      : t("systemStatus.keyMissing")
                  }
                />
              </div>
              <div className="flex items-center justify-between gap-2 py-0.5">
                <span className="text-[#D4E5DD]">{t("systemStatus.sarvamStt")}</span>
                <span
                  className={cn(
                    "h-2.5 w-2.5 shrink-0 rounded-full",
                    health?.sarvam_ready ? "bg-[#4ADE80]" : "bg-[#D9A65A]"
                  )}
                  title={
                    health?.sarvam_ready
                      ? t("systemStatus.connected")
                      : t("systemStatus.keyMissing")
                  }
                />
              </div>
              <div className="flex items-center justify-between gap-2 py-0.5">
                <span className="text-[#D4E5DD]">{t("systemStatus.geminiExtract")}</span>
                <span
                  className={cn(
                    "h-2.5 w-2.5 shrink-0 rounded-full",
                    health?.gemini_ready ? "bg-[#4ADE80]" : "bg-[#D9A65A]"
                  )}
                  title={
                    health?.gemini_ready
                      ? t("systemStatus.connected")
                      : t("systemStatus.keyMissing")
                  }
                />
              </div>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#F6F5EF] text-[#282E2B] lg:flex">
      <aside
        className={cn(
          "hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-30 lg:block transition-all duration-200",
          sidebarCollapsed ? "lg:w-20" : "lg:w-68"
        )}
      >
        {renderSidebarContent(sidebarCollapsed, false)}
      </aside>

      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/40"
            onClick={() => setMobileMenuOpen(false)}
          />
          <div className="relative z-10 w-68 max-w-[82vw]">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(false)}
              className="absolute right-3 top-4 rounded-md p-1 text-white/80 hover:bg-white/10"
              aria-label={t("nav.closeNav")}
            >
              <X className="h-5 w-5" />
            </button>
            {renderSidebarContent(false, true)}
          </div>
        </div>
      )}

      <div
        className={cn(
          "flex min-h-screen flex-1 flex-col transition-all duration-200",
          sidebarCollapsed ? "lg:pl-20" : "lg:pl-68"
        )}
      >
        <header className="sticky top-0 z-20 border-b border-[#E2DFD2] bg-[#FAF9F5]/95 backdrop-blur-xs">
          <div className="mx-auto flex min-h-16 max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-2 sm:px-6 lg:px-8">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                onClick={() => setMobileMenuOpen(true)}
                className="rounded-lg border border-[#D8D4C5] bg-white p-2 text-[#173D32] lg:hidden"
                aria-label={t("nav.openNav")}
              >
                <Menu className="h-4 w-4" />
              </button>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h1 className="font-heading truncate text-lg font-bold text-[#173D32] sm:text-xl">
                    {t(`pageTitles.${activeSection}`)}
                  </h1>
                  <span className="hidden rounded-md border border-[#E2DFD2] bg-[#ECEAE0] px-2.5 py-0.5 text-xs font-semibold text-[#3B443F] md:inline-block">
                    {settings.shop_name}
                  </span>
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2.5 sm:gap-3">
              {/* Global Customer Search */}
              <div className="relative hidden sm:block sm:w-52 md:w-60">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-[#748079]" />
                <input
                  type="search"
                  value={searchTerm}
                  onFocus={() => setSearchFocused(true)}
                  onBlur={() => setTimeout(() => setSearchFocused(false), 180)}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  placeholder={t("header.searchPlaceholder")}
                  aria-label={t("header.searchLabel")}
                  className="h-9 w-full rounded-lg border border-[#D5D1C3] bg-white pl-8 pr-3 text-sm text-[#282E2B] placeholder:text-[#7A847E] focus:border-[#39785B] focus:outline-none focus:ring-2 focus:ring-[#39785B]/25"
                />
                {searchFocused && searchTerm.trim() !== "" && (
                  <div className="absolute left-0 right-0 top-10 z-40 rounded-lg border border-[#E2DFD2] bg-white py-1 shadow-lg">
                    {filteredCustomers.length === 0 ? (
                      <div className="px-3 py-2 text-xs text-[#6B746F]">
                        {t("header.noSearchMatch")}
                      </div>
                    ) : (
                      filteredCustomers.map((cust) => (
                        <button
                          key={cust.id}
                          type="button"
                          onMouseDown={() => {
                            onSelectCustomerFromSearch(cust.id);
                            setSearchTerm("");
                            setSearchFocused(false);
                          }}
                          className="flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-[#F6F5EF] cursor-pointer"
                        >
                          <span className="font-medium text-[#282E2B]">
                            {cust.name}
                          </span>
                          <span className="tabular-nums text-xs font-semibold text-[#173D32]">
                            {formatCurrencyPaise(
                              cust.outstanding_paise > 0
                                ? cust.outstanding_paise
                                : cust.advance_paise,
                              uiLanguage
                            )}
                          </span>
                        </button>
                      ))
                    )}
                  </div>
                )}
              </div>

              {/* Clearly Visible Website Language Selector */}
              <div className="flex items-center gap-1.5 rounded-lg border border-[#D5D1C3] bg-white px-2.5 py-1">
                <Globe className="h-4 w-4 shrink-0 text-[#39785B]" />
                <select
                  aria-label={t("header.uiLanguageLabel")}
                  value={uiLanguage}
                  onChange={(e) =>
                    onUiLanguageChange(e.target.value as UiLanguage)
                  }
                  className="h-7 bg-transparent text-sm font-semibold text-[#173D32] focus:outline-none cursor-pointer"
                >
                  {SUPPORTED_LANGUAGES.map((lang) => (
                    <option key={lang.code} value={lang.code}>
                      {lang.nativeLabel}
                    </option>
                  ))}
                </select>
              </div>

              {/* Notifications */}
              <div className="relative" ref={notifRef}>
                <button
                  type="button"
                  onClick={() => setNotifOpen((prev) => !prev)}
                  className="relative flex h-9 w-9 items-center justify-center rounded-lg border border-[#D5D1C3] bg-white text-[#282E2B] hover:bg-[#ECEAE0] cursor-pointer"
                  aria-label={t("header.notifications")}
                >
                  <Bell className="h-4 w-4" />
                  {notifications.length > 0 && (
                    <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-[#D9A65A] px-1 text-[10px] font-bold text-[#173D32]">
                      {notifications.length}
                    </span>
                  )}
                </button>
                {notifOpen && (
                  <div className="absolute right-0 top-11 z-40 w-80 rounded-xl border border-[#E2DFD2] bg-white p-3.5 shadow-lg">
                    <div className="mb-2 flex items-center justify-between border-b border-[#ECEAE0] pb-2">
                      <span className="font-heading text-sm font-bold text-[#173D32]">
                        {t("header.ledgerAlerts")}
                      </span>
                      <Badge variant="neutral">{notifications.length}</Badge>
                    </div>
                    {notifications.length === 0 ? (
                      <p className="py-3 text-center text-xs text-[#6B746F]">
                        {t("header.alertsHealthy")}
                      </p>
                    ) : (
                      <div className="max-h-72 space-y-2 overflow-y-auto">
                        {notifications.map((n) => {
                          const formatted = formatNotif(n);
                          return (
                            <div
                              key={n.id}
                              className="rounded-lg border border-[#ECEAE0] bg-[#FAF9F5] p-2.5 text-xs"
                            >
                              <div className="font-semibold text-[#173D32]">
                                {formatted.title}
                              </div>
                              <div className="mt-0.5 text-[#55605A]">
                                {formatted.message}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Profile */}
              <div className="relative" ref={profileRef}>
                <button
                  type="button"
                  onClick={() => setProfileOpen((prev) => !prev)}
                  className="flex items-center gap-2 rounded-lg border border-[#D5D1C3] bg-white py-1 pl-1.5 pr-2.5 hover:bg-[#ECEAE0] cursor-pointer"
                  aria-label={t("header.profileLabel")}
                >
                  <span className="flex h-7 w-7 items-center justify-center rounded-md bg-[#173D32] text-xs font-bold text-[#D9A65A]">
                    {initials}
                  </span>
                  <span className="hidden text-left text-xs font-semibold text-[#282E2B] xl:block">
                    {settings.owner_name}
                  </span>
                </button>
                {profileOpen && (
                  <div className="absolute right-0 top-11 z-40 w-64 rounded-xl border border-[#E2DFD2] bg-white p-3.5 shadow-lg">
                    <div className="text-sm font-bold text-[#173D32]">
                      {settings.owner_name}
                    </div>
                    <div className="text-xs text-[#5E6862]">{settings.shop_name}</div>
                    <div className="mt-0.5 text-xs text-[#7A847E]">
                      {settings.location}
                    </div>
                    <div className="mt-3 border-t border-[#ECEAE0] pt-2">
                      <button
                        type="button"
                        onClick={() => {
                          setProfileOpen(false);
                          onNavigate("settings");
                        }}
                        className="w-full rounded-md bg-[#F6F5EF] px-2.5 py-1.5 text-left text-xs font-semibold text-[#173D32] hover:bg-[#ECEAE0] cursor-pointer"
                      >
                        {t("header.manageSettings")} →
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6 lg:px-8">
          {children}
        </main>
      </div>
    </div>
  );
}
