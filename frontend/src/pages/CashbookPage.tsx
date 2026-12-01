import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowDownLeft,
  ArrowUpRight,
  Download,
  Plus,
  Wallet,
} from "lucide-react";
import type { UiLanguage } from "@/i18n";
import { api, type CashbookEntry, type CashbookSummary } from "@/lib/api";
import { formatCurrencyPaise } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

interface CashbookPageProps {
  uiLanguage: UiLanguage;
  onDataChanged?: () => void;
}

export function CashbookPage({ uiLanguage, onDataChanged }: CashbookPageProps) {
  const todayStr = new Date().toISOString().slice(0, 10);
  const [dateFrom, setDateFrom] = useState(todayStr);
  const [dateTo, setDateTo] = useState(todayStr);
  const [methodFilter, setMethodFilter] = useState("all");
  const [typeFilter, setTypeFilter] = useState("all");
  const [summary, setSummary] = useState<CashbookSummary | null>(null);
  const [entries, setEntries] = useState<CashbookEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [addOpen, setAddOpen] = useState(false);
  const [entryType, setEntryType] = useState<"IN" | "OUT">("IN");
  const [entryMethod, setEntryMethod] = useState<"cash" | "bank" | "upi" | "other">("cash");
  const [entryAmount, setEntryAmount] = useState("");
  const [entryDate, setEntryDate] = useState(todayStr);
  const [entryDesc, setEntryDesc] = useState("");
  const [saving, setSaving] = useState(false);

  const loadCashbook = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [sum, list] = await Promise.all([
        api.cashbookSummary(dateFrom, dateTo),
        api.listCashbookEntries({
          dateFrom,
          dateTo,
          paymentMethod: methodFilter,
          entryType: typeFilter,
        }),
      ]);
      setSummary(sum);
      setEntries(list.entries);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load cashbook.");
    } finally {
      setLoading(false);
    }
  }, [dateFrom, dateTo, methodFilter, typeFilter]);

  useEffect(() => {
    loadCashbook();
  }, [loadCashbook]);

  async function handleAddEntry(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setSaving(true);
    try {
      await api.createCashbookEntry({
        entry_type: entryType,
        payment_method: entryMethod,
        amount_rupees: entryAmount,
        entry_date: entryDate,
        description: entryDesc,
      });
      setAddOpen(false);
      setEntryAmount("");
      setEntryDesc("");
      await loadCashbook();
      onDataChanged?.();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to add entry.");
    } finally {
      setSaving(false);
    }
  }

  function applyMonthPreset() {
    const now = new Date();
    const start = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-01`;
    setDateFrom(start);
    setDateTo(todayStr);
  }

  return (
    <div className="space-y-6">
      {errorMsg && (
        <div className="flex items-center gap-2 rounded-xl border border-[#DC2626]/30 bg-[#FEF2F2] px-4 py-3 text-sm text-[#991B1B]">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Cashbook KPIs */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-6">
        <Card className="border-t-4 border-t-[#173D32]">
          <CardHeader className="pb-2">
            <CardDescription>Opening Cash</CardDescription>
            <CardTitle className="font-heading tabular-nums text-xl font-extrabold text-[#173D32]">
              {formatCurrencyPaise(summary?.opening_cash_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card className="border-t-4 border-t-[#39785B]">
          <CardHeader className="pb-2">
            <CardDescription>Cash Received</CardDescription>
            <CardTitle className="font-heading tabular-nums text-xl font-extrabold text-[#265A42]">
              {formatCurrencyPaise(summary?.cash_received_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card className="border-t-4 border-t-[#D9A65A]">
          <CardHeader className="pb-2">
            <CardDescription>Cash Paid</CardDescription>
            <CardTitle className="font-heading tabular-nums text-xl font-extrabold text-[#9C681B]">
              {formatCurrencyPaise(summary?.cash_paid_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card className="border-t-4 border-t-[#173D32]">
          <CardHeader className="pb-2">
            <CardDescription>Expected Closing Cash</CardDescription>
            <CardTitle className="font-heading tabular-nums text-xl font-extrabold text-[#173D32]">
              {formatCurrencyPaise(summary?.expected_closing_cash_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card className="border-t-4 border-t-[#39785B]">
          <CardHeader className="pb-2">
            <CardDescription>Monthly Inflow</CardDescription>
            <CardTitle className="font-heading tabular-nums text-xl font-extrabold text-[#265A42]">
              {formatCurrencyPaise(summary?.monthly_inflow_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
        </Card>
        <Card className="border-t-4 border-t-[#B91C1C]">
          <CardHeader className="pb-2">
            <CardDescription>Monthly Outflow</CardDescription>
            <CardTitle className="font-heading tabular-nums text-xl font-extrabold text-[#991B1B]">
              {formatCurrencyPaise(summary?.monthly_outflow_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
        </Card>
      </div>

      {/* Filters & Actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="w-36" />
          <span className="text-xs text-[#5E6862]">to</span>
          <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="w-36" />
          <Button type="button" size="sm" variant="outline" onClick={() => { setDateFrom(todayStr); setDateTo(todayStr); }}>
            Today
          </Button>
          <Button type="button" size="sm" variant="outline" onClick={applyMonthPreset}>
            This Month
          </Button>
          <select
            value={methodFilter}
            onChange={(e) => setMethodFilter(e.target.value)}
            className="h-9 rounded-lg border border-[#D5D1C3] bg-white px-2.5 text-xs"
          >
            <option value="all">All Methods</option>
            <option value="cash">Cash</option>
            <option value="upi">UPI</option>
            <option value="bank">Bank</option>
            <option value="other">Other</option>
          </select>
          <select
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="h-9 rounded-lg border border-[#D5D1C3] bg-white px-2.5 text-xs"
          >
            <option value="all">IN & OUT</option>
            <option value="IN">IN Only</option>
            <option value="OUT">OUT Only</option>
          </select>
        </div>

        <div className="flex gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => window.open(`/api/cashbook/csv?date_from=${dateFrom}&date_to=${dateTo}`, "_blank")}
          >
            <Download className="h-4 w-4" />
            Export CSV
          </Button>
          <Button type="button" onClick={() => setAddOpen(true)}>
            <Plus className="h-4 w-4" />
            Add Cash/Bank Entry
          </Button>
        </div>
      </div>

      {/* Entries Table */}
      <Card>
        <CardHeader className="border-b border-[#ECEAE0]">
          <CardTitle className="flex items-center gap-2 text-base">
            <Wallet className="h-4 w-4 text-[#39785B]" />
            Cashbook Entries ({entries.length})
          </CardTitle>
          <CardDescription>
            Automatically reflects cash customer payments, supplier payments, cash sales/purchases, and expenses. Credit sales are excluded.
          </CardDescription>
        </CardHeader>
        <CardContent className="p-0">
          {loading ? (
            <div className="py-10 text-center text-sm text-[#5E6862]">Loading cashbook...</div>
          ) : entries.length === 0 ? (
            <div className="py-12 text-center text-sm text-[#5E6862]">
              No cashbook entries in the selected date range.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-sm">
                <thead className="bg-[#FAF9F5] text-xs font-semibold text-[#5E6862]">
                  <tr>
                    <th className="px-4 py-3">Date</th>
                    <th className="px-4 py-3">Type</th>
                    <th className="px-4 py-3">Method</th>
                    <th className="px-4 py-3 text-right">Amount</th>
                    <th className="px-4 py-3">Party / Invoice</th>
                    <th className="px-4 py-3">Description</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#ECEAE0] bg-white">
                  {entries.map((e) => (
                    <tr key={e.id} className="hover:bg-[#FAF9F5]">
                      <td className="px-4 py-3 text-xs text-[#5E6862]">{e.entry_date}</td>
                      <td className="px-4 py-3">
                        <Badge variant={e.entry_type === "IN" ? "success" : "amber"}>
                          {e.entry_type === "IN" ? (
                            <span className="inline-flex items-center gap-1"><ArrowDownLeft className="h-3 w-3" /> IN</span>
                          ) : (
                            <span className="inline-flex items-center gap-1"><ArrowUpRight className="h-3 w-3" /> OUT</span>
                          )}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 text-xs font-semibold uppercase">{e.payment_method}</td>
                      <td className={`tabular-nums px-4 py-3 text-right font-bold ${e.entry_type === "IN" ? "text-[#265A42]" : "text-[#9C681B]"}`}>
                        {formatCurrencyPaise(e.amount_paise, uiLanguage)}
                      </td>
                      <td className="px-4 py-3 text-xs text-[#173D32]">
                        {[e.customer_name, e.supplier_name, e.invoice_number].filter(Boolean).join(" • ") || "—"}
                      </td>
                      <td className="px-4 py-3 text-xs text-[#5E6862]">{e.description || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      <Dialog open={addOpen} onOpenChange={setAddOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Record Cash / Bank / UPI Entry</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleAddEntry} className="space-y-3">
            <div className="flex gap-2">
              {(["IN", "OUT"] as const).map((et) => (
                <button
                  key={et}
                  type="button"
                  onClick={() => setEntryType(et)}
                  className={`flex-1 rounded-lg border py-2 text-xs font-semibold cursor-pointer ${
                    entryType === et ? "border-[#173D32] bg-[#173D32] text-white" : "border-[#D5D1C3]"
                  }`}
                >
                  {et === "IN" ? "Money IN (Receipt)" : "Money OUT (Payment)"}
                </button>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-3">
              <select
                value={entryMethod}
                onChange={(e) => setEntryMethod(e.target.value as "cash" | "bank" | "upi" | "other")}
                className="h-10 rounded-lg border border-[#D5D1C3] bg-white px-3 text-sm"
              >
                <option value="cash">Cash</option>
                <option value="upi">UPI</option>
                <option value="bank">Bank</option>
                <option value="other">Other</option>
              </select>
              <Input type="date" value={entryDate} onChange={(e) => setEntryDate(e.target.value)} required />
            </div>
            <Input
              type="number"
              step="0.01"
              min="0.01"
              value={entryAmount}
              onChange={(e) => setEntryAmount(e.target.value)}
              placeholder="Amount (₹)"
              required
            />
            <Input value={entryDesc} onChange={(e) => setEntryDesc(e.target.value)} placeholder="Description (e.g., Counter float, tea expense)" />
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setAddOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={saving}>{saving ? "Saving..." : "Save Entry"}</Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
