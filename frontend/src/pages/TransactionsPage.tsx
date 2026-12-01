import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Search } from "lucide-react";
import type { UiLanguage } from "@/i18n";
import {
  api,
  type CustomerSummary,
  type TransactionRecord,
} from "@/lib/api";
import { formatCurrencyPaise, formatUtcTimestamp } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";

interface TransactionsPageProps {
  customers: CustomerSummary[];
  uiLanguage: UiLanguage;
  refreshToken: number;
  onOpenCustomer: (customerId: number) => void;
}

export function TransactionsPage({
  customers,
  uiLanguage,
  refreshToken,
  onOpenCustomer,
}: TransactionsPageProps) {
  const { t } = useTranslation();
  const [customerId, setCustomerId] = useState<string>("");
  const [txType, setTxType] = useState<string>("all");
  const [search, setSearch] = useState("");
  const [transactions, setTransactions] = useState<TransactionRecord[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    api
      .listTransactions({
        customerId: customerId ? Number(customerId) : null,
        txType,
        q: search,
      })
      .then((res) => {
        if (!cancelled) setTransactions(res.transactions);
      })
      .catch(() => {
        if (!cancelled) setTransactions([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [customerId, txType, search, refreshToken]);

  return (
    <Card>
      <CardHeader className="border-b border-[#ECEAE0]">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <CardTitle className="text-lg">{t("transactions.title")}</CardTitle>
            <CardDescription>{t("transactions.subtitle")}</CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="relative w-56">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-[#748079]" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={t("transactions.searchPlaceholder")}
                className="pl-8"
              />
            </div>
            <select
              aria-label={t("transactions.allCustomers")}
              value={customerId}
              onChange={(e) => setCustomerId(e.target.value)}
              className="h-9 rounded-lg border border-[#D5D1C3] bg-white px-3 text-sm text-[#282E2B] focus:border-[#39785B] focus:outline-none"
            >
              <option value="">{t("transactions.allCustomers")}</option>
              {customers.map((c) => (
                <option key={c.id} value={String(c.id)}>
                  {c.name}
                </option>
              ))}
            </select>
            <select
              aria-label={t("transactions.allTypes")}
              value={txType}
              onChange={(e) => setTxType(e.target.value)}
              className="h-9 rounded-lg border border-[#D5D1C3] bg-white px-3 text-sm text-[#282E2B] focus:border-[#39785B] focus:outline-none"
            >
              <option value="all">{t("transactions.allTypes")}</option>
              <option value="CREDIT_PURCHASE">{t("txTypes.CREDIT_PURCHASE")}</option>
              <option value="PAYMENT">{t("txTypes.PAYMENT")}</option>
              <option value="FRACTIONAL_PAYMENT">
                {t("txTypes.FRACTIONAL_PAYMENT")}
              </option>
              <option value="ADVANCE_DEPOSIT">{t("txTypes.ADVANCE_DEPOSIT")}</option>
              <option value="ADVANCE_ADJUSTMENT">
                {t("txTypes.ADVANCE_ADJUSTMENT")}
              </option>
              <option value="opening_balance">{t("txTypes.opening_balance")}</option>
            </select>
          </div>
        </div>
      </CardHeader>

      <CardContent className="p-0">
        {loading ? (
          <div className="px-5 py-12 text-center text-sm text-[#5E6862]">
            {t("transactions.loading")}
          </div>
        ) : transactions.length === 0 ? (
          <div className="px-5 py-12 text-center text-sm text-[#5E6862]">
            {t("transactions.noMatch")}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead className="bg-[#FAF9F5] text-xs font-semibold text-[#5E6862]">
                <tr>
                  <th className="px-5 py-3">{t("transactions.colDate")}</th>
                  <th className="px-5 py-3">{t("transactions.colCustomer")}</th>
                  <th className="px-5 py-3">{t("transactions.colType")}</th>
                  <th className="px-5 py-3 text-right">
                    {t("transactions.colAmount")}
                  </th>
                  <th className="px-5 py-3">{t("transactions.colWallet")}</th>
                  <th className="px-5 py-3">{t("transactions.colSource")}</th>
                  <th className="px-5 py-3">{t("transactions.colStatus")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#ECEAE0]">
                {transactions.map((tx) => (
                  <tr key={tx.id} className="hover:bg-[#FAF9F5]">
                    <td className="whitespace-nowrap px-5 py-3.5 text-xs text-[#5E6862]">
                      {formatUtcTimestamp(tx.created_at, uiLanguage)}
                    </td>
                    <td className="px-5 py-3.5">
                      <button
                        type="button"
                        onClick={() => onOpenCustomer(tx.customer_id)}
                        className="font-semibold text-[#173D32] hover:underline cursor-pointer"
                      >
                        {tx.customer_name}
                      </button>
                    </td>
                    <td className="px-5 py-3.5">
                      <Badge
                        variant={
                          tx.type === "payment" ||
                          tx.type === "PAYMENT" ||
                          tx.type === "FRACTIONAL_PAYMENT" ||
                          tx.type === "ADVANCE_DEPOSIT"
                            ? "success"
                            : tx.type === "credit" || tx.type === "CREDIT_PURCHASE"
                            ? "amber"
                            : "neutral"
                        }
                      >
                        {t(`txTypes.${tx.type}`)}
                        {tx.amount_type === "FRACTION" &&
                        tx.numerator &&
                        tx.denominator
                          ? ` (${tx.numerator}/${tx.denominator})`
                          : ""}
                      </Badge>
                      {tx.description && (
                        <div className="mt-0.5 text-xs text-[#5E6862]">
                          {tx.description}
                        </div>
                      )}
                    </td>
                    <td className="tabular-nums whitespace-nowrap px-5 py-3.5 text-right font-bold text-[#282E2B]">
                      {formatCurrencyPaise(tx.amount_paise, uiLanguage)}
                    </td>
                    <td className="whitespace-nowrap px-5 py-3.5 text-xs text-[#4E5752]">
                      <div>
                        {t("customers.outLabel")}{" "}
                        {formatCurrencyPaise(
                          tx.resulting_outstanding_paise ?? 0,
                          uiLanguage
                        )}
                      </div>
                      <div className="text-[#265A42]">
                        {t("customers.advLabel")}{" "}
                        {formatCurrencyPaise(
                          tx.resulting_advance_paise ?? 0,
                          uiLanguage
                        )}
                        {tx.advance_adjustment_paise
                          ? ` (${
                              tx.advance_adjustment_paise > 0 ? "+" : ""
                            }${formatCurrencyPaise(
                              tx.advance_adjustment_paise,
                              uiLanguage
                            )})`
                          : ""}
                      </div>
                    </td>
                    <td className="max-w-[280px] px-5 py-3.5 text-xs text-[#5E6862]">
                      <span className="mr-1.5 inline-block rounded bg-[#ECEAE0] px-1.5 py-0.5 text-[11px] font-semibold text-[#3B443F]">
                        {tx.source_kind === "Voice"
                          ? t("transactions.sourceVoice")
                          : t("transactions.sourceManual")}
                      </span>
                      {tx.source_transcript
                        ? tx.source_transcript
                        : t("transactions.sourceManual")}
                    </td>
                    <td className="px-5 py-3.5">
                      <Badge variant="success">
                        {t("transactions.statusConfirmed")}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
