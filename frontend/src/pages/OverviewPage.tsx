import { useTranslation } from "react-i18next";
import { ArrowRight, IndianRupee, TrendingDown, TrendingUp, Users } from "lucide-react";
import type { UiLanguage } from "@/i18n";
import {
  type DashboardData,
  type LanguageOption,
} from "@/lib/api";
import { formatCurrencyPaise, formatUtcTimestamp } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { VoiceRecorderPanel } from "@/components/VoiceRecorderPanel";

interface OverviewPageProps {
  dashboard: DashboardData | null;
  uiLanguage: UiLanguage;
  voiceLanguage: LanguageOption;
  onVoiceLanguageChange: (lang: LanguageOption) => void;
  sarvamReady: boolean;
  geminiReady: boolean;
  onRefresh: () => void;
  onOpenCustomer: (customerId: number) => void;
  onOpenReminder: (customerId: number) => void;
  onViewAllTransactions: () => void;
  onViewAllCustomers: () => void;
}

export function OverviewPage({
  dashboard,
  uiLanguage,
  voiceLanguage,
  onVoiceLanguageChange,
  sarvamReady,
  geminiReady,
  onRefresh,
  onOpenCustomer,
  onOpenReminder,
  onViewAllTransactions,
  onViewAllCustomers,
}: OverviewPageProps) {
  const { t } = useTranslation();

  return (
    <div className="space-y-6">
      {/* Top 4 KPI Cards */}
      <section
        aria-label={t("pageTitles.overview")}
        className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
      >
        {/* 1. Prominent Total Outstanding Balance */}
        <Card className="border-[#173D32] bg-[#173D32] text-white">
          <CardContent className="p-5">
            <div className="flex items-start justify-between gap-2">
              <span className="text-xs font-semibold tracking-wide text-[#CBE0D6]">
                {t("terms.outstandingBalance")}
              </span>
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#D9A65A]/20 text-[#D9A65A]">
                <IndianRupee className="h-4 w-4" />
              </span>
            </div>
            <div className="font-heading tabular-nums mt-3 text-3xl font-extrabold text-white">
              {formatCurrencyPaise(
                dashboard?.total_outstanding_paise ?? 0,
                uiLanguage
              )}
            </div>
            <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-xs text-[#BBD6C9]">
              <span>
                {t("overview.outstandingSubtitle", {
                  count: dashboard?.due_customers_count ?? 0,
                })}
              </span>
              {dashboard && dashboard.total_advance_paise > 0 && (
                <span className="font-medium text-[#D9A65A]">
                  {t("overview.advanceNote", {
                    amount: formatCurrencyPaise(
                      dashboard.total_advance_paise,
                      uiLanguage
                    ),
                  })}
                </span>
              )}
            </div>
          </CardContent>
        </Card>

        {/* 2. Credit Given Today */}
        <Card className="border-t-4 border-t-[#D9A65A]">
          <CardContent className="p-5">
            <div className="flex items-start justify-between gap-2">
              <span className="text-xs font-semibold tracking-wide text-[#5E6862]">
                {t("overview.creditToday")}
              </span>
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#D9A65A]/15 text-[#9C681B]">
                <TrendingUp className="h-4 w-4" />
              </span>
            </div>
            <div className="font-heading tabular-nums mt-3 text-2xl font-extrabold text-[#173D32]">
              {formatCurrencyPaise(dashboard?.credit_today_paise ?? 0, uiLanguage)}
            </div>
            <div className="mt-2 text-xs text-[#5E6862]">
              {t("overview.creditTodaySub")}
            </div>
          </CardContent>
        </Card>

        {/* 3. Payment Received Today */}
        <Card className="border-t-4 border-t-[#39785B]">
          <CardContent className="p-5">
            <div className="flex items-start justify-between gap-2">
              <span className="text-xs font-semibold tracking-wide text-[#5E6862]">
                {t("overview.paymentsToday")}
              </span>
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#39785B]/15 text-[#265A42]">
                <TrendingDown className="h-4 w-4" />
              </span>
            </div>
            <div className="font-heading tabular-nums mt-3 text-2xl font-extrabold text-[#265A42]">
              {formatCurrencyPaise(
                dashboard?.payment_today_paise ?? 0,
                uiLanguage
              )}
            </div>
            <div className="mt-2 text-xs text-[#5E6862]">
              {t("overview.paymentsTodaySub", {
                count: dashboard?.transactions_today_count ?? 0,
              })}
            </div>
          </CardContent>
        </Card>

        {/* 4. Total Customers */}
        <Card className="border-t-4 border-t-[#173D32]/60">
          <CardContent className="p-5">
            <div className="flex items-start justify-between gap-2">
              <span className="text-xs font-semibold tracking-wide text-[#5E6862]">
                {t("terms.totalCustomers")}
              </span>
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#ECEAE0] text-[#173D32]">
                <Users className="h-4 w-4" />
              </span>
            </div>
            <div className="font-heading tabular-nums mt-3 text-2xl font-extrabold text-[#173D32]">
              {dashboard ? dashboard.total_customers : 0}
            </div>
            <div className="mt-2 text-xs text-[#5E6862]">
              {t("overview.totalCustomersSub", {
                count: dashboard?.total_transactions ?? 0,
              })}
            </div>
          </CardContent>
        </Card>
      </section>

      {/* Large Voice Recording Panel */}
      <VoiceRecorderPanel
        uiLanguage={uiLanguage}
        voiceLanguage={voiceLanguage}
        onVoiceLanguageChange={onVoiceLanguageChange}
        sarvamReady={sarvamReady}
        geminiReady={geminiReady}
        compact
        onTransactionsSaved={onRefresh}
      />

      {/* Lower Two-Column Ledger Tables */}
      <section className="grid grid-cols-1 gap-6 xl:grid-cols-[1.45fr_1fr]">
        {/* Recent Transactions */}
        <Card>
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-[#ECEAE0]">
            <div>
              <CardTitle>{t("overview.recentTransactions")}</CardTitle>
              <CardDescription>
                {t("overview.recentTransactionsSub")}
              </CardDescription>
            </div>
            <Button variant="ghost" size="sm" onClick={onViewAllTransactions}>
              {t("overview.fullDaybook")}
              <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </CardHeader>
          <CardContent className="p-0">
            {!dashboard || dashboard.recent_transactions.length === 0 ? (
              <div className="px-5 py-10 text-center text-sm text-[#5E6862]">
                {t("overview.noTransactions")}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-sm">
                  <thead className="bg-[#FAF9F5] text-xs font-semibold text-[#5E6862]">
                    <tr>
                      <th className="px-4 py-3">{t("transactions.colDate")}</th>
                      <th className="px-4 py-3">{t("transactions.colCustomer")}</th>
                      <th className="px-4 py-3">{t("transactions.colType")}</th>
                      <th className="px-4 py-3 text-right">
                        {t("transactions.colAmount")}
                      </th>
                      <th className="px-4 py-3">{t("transactions.colSource")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#ECEAE0]">
                    {dashboard.recent_transactions.slice(0, 8).map((tx) => (
                      <tr
                        key={tx.id}
                        className="hover:bg-[#FAF9F5] cursor-pointer"
                        onClick={() => onOpenCustomer(tx.customer_id)}
                      >
                        <td className="whitespace-nowrap px-4 py-3 text-xs text-[#5E6862]">
                          {formatUtcTimestamp(tx.created_at, uiLanguage)}
                        </td>
                        <td className="px-4 py-3 font-semibold text-[#173D32]">
                          {tx.customer_name}
                        </td>
                        <td className="px-4 py-3">
                          <Badge
                            variant={
                              tx.type === "payment" ||
                              tx.type === "PAYMENT" ||
                              tx.type === "FRACTIONAL_PAYMENT" ||
                              tx.type === "ADVANCE_DEPOSIT"
                                ? "success"
                                : tx.type === "credit" ||
                                  tx.type === "CREDIT_PURCHASE"
                                ? "amber"
                                : "neutral"
                            }
                          >
                            {tx.type === "CREDIT_PURCHASE" || tx.type === "credit"
                              ? t("txTypes.shortPurchase")
                              : tx.type === "FRACTIONAL_PAYMENT"
                              ? t("txTypes.shortFractional", {
                                  num: tx.numerator ?? "?",
                                  den: tx.denominator ?? "?",
                                })
                              : tx.type === "ADVANCE_DEPOSIT"
                              ? t("txTypes.shortAdvance")
                              : tx.type === "ADVANCE_ADJUSTMENT"
                              ? t("txTypes.shortAdjustment")
                              : tx.type === "PAYMENT" || tx.type === "payment"
                              ? t("txTypes.shortPayment")
                              : t("txTypes.shortOpening")}
                          </Badge>
                        </td>
                        <td className="tabular-nums whitespace-nowrap px-4 py-3 text-right font-semibold text-[#282E2B]">
                          {formatCurrencyPaise(tx.amount_paise, uiLanguage)}
                        </td>
                        <td className="max-w-[220px] truncate px-4 py-3 text-xs text-[#5E6862]">
                          {tx.source_transcript
                            ? tx.source_transcript
                            : t("transactions.sourceManual")}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Customers with Outstanding Dues */}
        <Card>
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-[#ECEAE0]">
            <div>
              <CardTitle>{t("overview.customersWithDues")}</CardTitle>
              <CardDescription>
                {t("overview.customersWithDuesSub")}
              </CardDescription>
            </div>
            <Button variant="ghost" size="sm" onClick={onViewAllCustomers}>
              {t("overview.allParties")}
              <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </CardHeader>
          <CardContent className="p-0">
            {!dashboard || dashboard.top_outstanding_customers.length === 0 ? (
              <div className="px-5 py-10 text-center text-sm text-[#5E6862]">
                {t("overview.noPendingDues")}
              </div>
            ) : (
              <div className="divide-y divide-[#ECEAE0]">
                {dashboard.top_outstanding_customers.slice(0, 6).map((cust) => (
                  <div
                    key={cust.id}
                    className="flex items-center justify-between gap-3 px-4 py-3.5 hover:bg-[#FAF9F5]"
                  >
                    <button
                      type="button"
                      onClick={() => onOpenCustomer(cust.id)}
                      className="min-w-0 flex-1 text-left cursor-pointer"
                    >
                      <div className="truncate font-semibold text-[#173D32] hover:underline">
                        {cust.name}
                      </div>
                      <div className="text-xs text-[#5E6862]">
                        {t("overview.entriesCount", {
                          count: cust.transaction_count,
                        })}{" "}
                        • {t("terms.creditGiven")}{" "}
                        {formatCurrencyPaise(cust.credit_paise, uiLanguage)}
                      </div>
                    </button>
                    <div className="flex items-center gap-3">
                      <div className="text-right">
                        <div className="tabular-nums text-sm font-bold text-[#9C681B]">
                          {formatCurrencyPaise(cust.outstanding_paise, uiLanguage)}
                        </div>
                        <div className="text-xs text-[#5E6862]">
                          {cust.advance_paise > 0
                            ? t("overview.advShort", {
                                amount: formatCurrencyPaise(
                                  cust.advance_paise,
                                  uiLanguage
                                ),
                              })
                            : t("overview.dueLabel")}
                        </div>
                      </div>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => onOpenReminder(cust.id)}
                      >
                        {t("overview.remindBtn")}
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </section>
    </div>
  );
}
