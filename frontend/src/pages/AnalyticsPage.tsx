import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, BarChart3, TrendingUp } from "lucide-react";
import type { UiLanguage } from "@/i18n";
import { api, type AnalyticsResponse } from "@/lib/api";
import { formatCurrencyPaise } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";

interface AnalyticsPageProps {
  uiLanguage: UiLanguage;
}

function BarSeries({
  title,
  items,
  uiLanguage,
  color = "#39785B",
}: {
  title: string;
  items: Array<{ label: string; valuePaise: number }>;
  uiLanguage: UiLanguage;
  color?: string;
}) {
  const maxVal = Math.max(1, ...items.map((i) => i.valuePaise));
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-sm font-bold text-[#173D32]">{title}</CardTitle>
      </CardHeader>
      <CardContent>
        {items.length === 0 ? (
          <div className="py-8 text-center text-xs text-[#6B746F]">No data in selected range.</div>
        ) : (
          <div className="space-y-2.5">
            {items.map((it, idx) => (
              <div key={idx} className="space-y-1">
                <div className="flex justify-between text-xs">
                  <span className="truncate font-medium text-[#282E2B]">{it.label}</span>
                  <span className="tabular-nums font-semibold text-[#173D32]">
                    {formatCurrencyPaise(it.valuePaise, uiLanguage)}
                  </span>
                </div>
                <div className="h-2.5 w-full overflow-hidden rounded-full bg-[#ECEAE0]">
                  <div
                    className="h-full rounded-full transition-all"
                    style={{
                      width: `${Math.max(4, Math.round((it.valuePaise / maxVal) * 100))}%`,
                      backgroundColor: color,
                    }}
                  />
                </div>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function AnalyticsPage({ uiLanguage }: AnalyticsPageProps) {
  const [preset, setPreset] = useState("30d");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [data, setData] = useState<AnalyticsResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadAnalytics = useCallback(async () => {
    setErrorMsg(null);
    try {
      const res = await api.getAnalytics(preset, dateFrom, dateTo);
      setData(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load analytics.");
    }
  }, [preset, dateFrom, dateTo]);

  useEffect(() => {
    if (preset === "custom" && (!dateFrom || !dateTo)) return;
    loadAnalytics();
  }, [loadAnalytics, preset, dateFrom, dateTo]);

  const k = data?.kpis;
  const p = data?.profit;
  const c = data?.charts;

  return (
    <div className="space-y-6">
      {errorMsg && (
        <div className="flex items-center gap-2 rounded-xl border border-[#DC2626]/30 bg-[#FEF2F2] px-4 py-3 text-sm text-[#991B1B]">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-[#D5D1C3] bg-white p-1.5">
          {[
            { id: "today", label: "Today" },
            { id: "7d", label: "Last 7 Days" },
            { id: "30d", label: "Last 30 Days" },
            { id: "current_month", label: "Current Month" },
            { id: "prev_month", label: "Previous Month" },
            { id: "custom", label: "Custom Range" },
          ].map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setPreset(opt.id)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold cursor-pointer ${
                preset === opt.id
                  ? "bg-[#173D32] text-white"
                  : "text-[#5E6862] hover:bg-[#F6F5EF]"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        {preset === "custom" && (
          <div className="flex items-center gap-2">
            <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="w-36 h-9" />
            <span className="text-xs">to</span>
            <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="w-36 h-9" />
          </div>
        )}
      </div>

      {/* 10 Business KPI Cards */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        {[
          { label: "Today's Sales", val: k?.today_sales_paise ?? 0, accent: "#39785B" },
          { label: "Today's Purchases", val: k?.today_purchases_paise ?? 0, accent: "#D9A65A" },
          { label: "Today's Expenses", val: k?.today_expenses_paise ?? 0, accent: "#B91C1C" },
          { label: "Today's Collections", val: k?.today_collections_paise ?? 0, accent: "#173D32" },
          { label: "Monthly Sales", val: k?.monthly_sales_paise ?? 0, accent: "#39785B" },
          { label: "Monthly Purchases", val: k?.monthly_purchases_paise ?? 0, accent: "#D9A65A" },
          { label: "Monthly Expenses", val: k?.monthly_expenses_paise ?? 0, accent: "#B91C1C" },
          { label: "Customer Dues", val: k?.total_outstanding_dues_paise ?? 0, accent: "#D9A65A" },
          { label: "Supplier Payables", val: k?.total_supplier_payables_paise ?? 0, accent: "#9C681B" },
          { label: "Customer Advances", val: k?.total_advance_balances_paise ?? 0, accent: "#39785B" },
        ].map((card) => (
          <Card key={card.label} style={{ borderTopWidth: 4, borderTopColor: card.accent }}>
            <CardHeader className="pb-1.5">
              <CardDescription>{card.label}</CardDescription>
              <CardTitle className="font-heading tabular-nums text-xl font-extrabold text-[#173D32]">
                {formatCurrencyPaise(card.val, uiLanguage)}
              </CardTitle>
            </CardHeader>
          </Card>
        ))}
      </div>

      {/* Profit & Margin Summary */}
      <Card>
        <CardHeader className="border-b border-[#ECEAE0]">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2 text-base">
                <TrendingUp className="h-4 w-4 text-[#39785B]" />
                Revenue vs Estimated Profit ({data?.date_from} to {data?.date_to})
              </CardTitle>
              <CardDescription>
                Sales Revenue is separated from Gross Profit and Net Profit. Unpaid supplier bills and credit sales are excluded from cash flow.
              </CardDescription>
            </div>
            <Badge variant={p?.has_sufficient_cost_data ? "success" : "amber"}>
              {p?.has_sufficient_cost_data ? "Cost Data Available" : "Add Product Purchase Cost for Profit"}
            </Badge>
          </div>
        </CardHeader>
        <CardContent className="grid grid-cols-2 gap-4 pt-5 sm:grid-cols-5">
          <div className="rounded-lg bg-[#FAF9F5] p-3">
            <div className="text-xs text-[#5E6862]">Sales Revenue (Not Profit)</div>
            <div className="font-heading tabular-nums text-lg font-bold text-[#173D32]">
              {formatCurrencyPaise(p?.sales_revenue_paise ?? 0, uiLanguage)}
            </div>
          </div>
          <div className="rounded-lg bg-[#FAF9F5] p-3">
            <div className="text-xs text-[#5E6862]">Cost of Goods Sold (COGS)</div>
            <div className="font-heading tabular-nums text-lg font-bold text-[#9C681B]">
              {formatCurrencyPaise(p?.cogs_paise ?? 0, uiLanguage)}
            </div>
          </div>
          <div className="rounded-lg bg-[#FAF9F5] p-3">
            <div className="text-xs text-[#5E6862]">Operating Expenses</div>
            <div className="font-heading tabular-nums text-lg font-bold text-[#991B1B]">
              {formatCurrencyPaise(p?.expenses_paise ?? 0, uiLanguage)}
            </div>
          </div>
          <div className="rounded-lg border border-[#39785B]/30 bg-[#F0F7F3] p-3">
            <div className="text-xs font-semibold text-[#265A42]">Estimated Gross Profit</div>
            <div className="font-heading tabular-nums text-lg font-extrabold text-[#265A42]">
              {p?.has_sufficient_cost_data
                ? formatCurrencyPaise(p.gross_profit_paise, uiLanguage)
                : "N/A"}
            </div>
          </div>
          <div className="rounded-lg border border-[#173D32]/25 bg-[#173D32]/5 p-3">
            <div className="text-xs font-semibold text-[#173D32]">Estimated Net Profit</div>
            <div className="font-heading tabular-nums text-lg font-extrabold text-[#173D32]">
              {p?.has_sufficient_cost_data
                ? formatCurrencyPaise(p.net_profit_paise, uiLanguage)
                : "N/A"}
            </div>
          </div>
        </CardContent>
      </Card>

      {/* 9 Visual Analytics Charts */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <BarSeries
          title="1. Daily Sales Trend"
          items={(c?.daily_sales_trend ?? []).map((d) => ({ label: d.date, valuePaise: d.sales_paise }))}
          uiLanguage={uiLanguage}
          color="#39785B"
        />
        <BarSeries
          title="2. Monthly Sales Trend"
          items={(c?.monthly_sales_trend ?? []).map((m) => ({ label: m.month, valuePaise: m.sales_paise }))}
          uiLanguage={uiLanguage}
          color="#173D32"
        />
        <BarSeries
          title="3. Purchase vs Sales Comparison"
          items={[
            { label: "Sales Revenue", valuePaise: c?.purchase_vs_sales.sales_paise ?? 0 },
            { label: "Purchases", valuePaise: c?.purchase_vs_sales.purchases_paise ?? 0 },
          ]}
          uiLanguage={uiLanguage}
          color="#D9A65A"
        />
        <BarSeries
          title="4. Expense Breakdown"
          items={(c?.expense_breakdown ?? []).map((e) => ({ label: e.category, valuePaise: e.amount_paise }))}
          uiLanguage={uiLanguage}
          color="#B91C1C"
        />
        <BarSeries
          title="5. Top Customer Outstanding Dues"
          items={(c?.customer_outstanding_balances ?? []).map((x) => ({ label: x.name, valuePaise: x.amount_paise }))}
          uiLanguage={uiLanguage}
          color="#D9A65A"
        />
        <BarSeries
          title="6. Top Supplier Payable Balances"
          items={(c?.supplier_payable_balances ?? []).map((x) => ({ label: x.name, valuePaise: x.amount_paise }))}
          uiLanguage={uiLanguage}
          color="#9C681B"
        />
        <BarSeries
          title="7. Inventory Valuation (Cost vs Selling)"
          items={[
            { label: "Purchase Value", valuePaise: c?.inventory_valuation.purchase_value_paise ?? 0 },
            { label: "Selling Value", valuePaise: c?.inventory_valuation.selling_value_paise ?? 0 },
          ]}
          uiLanguage={uiLanguage}
          color="#39785B"
        />
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-sm font-bold text-[#173D32]">
              <BarChart3 className="h-4 w-4 text-[#39785B]" />
              8. Stock Health Distribution
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {[
              { label: "In Stock", count: c?.low_stock_distribution.in_stock ?? 0, color: "#39785B" },
              { label: "Low Stock", count: c?.low_stock_distribution.low_stock ?? 0, color: "#D9A65A" },
              { label: "Out of Stock", count: c?.low_stock_distribution.out_of_stock ?? 0, color: "#B91C1C" },
            ].map((row) => (
              <div key={row.label} className="flex items-center justify-between rounded-lg bg-[#FAF9F5] px-3 py-2 text-xs">
                <span className="flex items-center gap-2 font-medium">
                  <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: row.color }} />
                  {row.label}
                </span>
                <span className="font-bold text-[#173D32]">{row.count}</span>
              </div>
            ))}
          </CardContent>
        </Card>
        <BarSeries
          title="9. Cash Inflow vs Outflow (Cashbook)"
          items={(c?.cash_inflow_vs_outflow ?? []).flatMap((cf) => [
            { label: `${cf.date} IN`, valuePaise: cf.inflow_paise },
            { label: `${cf.date} OUT`, valuePaise: cf.outflow_paise },
          ])}
          uiLanguage={uiLanguage}
          color="#173D32"
        />
      </div>
    </div>
  );
}
