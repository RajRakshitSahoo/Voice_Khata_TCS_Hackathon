import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Download,
  Plus,
  Search,
  Truck,
} from "lucide-react";
import type { UiLanguage } from "@/i18n";
import {
  api,
  type SupplierDashboardData,
  type SupplierSummary,
  type SupplierTransaction,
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
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

interface SuppliersPageProps {
  uiLanguage: UiLanguage;
  onDataChanged: () => void;
}

export function SuppliersPage({ uiLanguage, onDataChanged }: SuppliersPageProps) {
  const [dashboard, setDashboard] = useState<SupplierDashboardData | null>(null);
  const [suppliers, setSuppliers] = useState<SupplierSummary[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<{ supplier: SupplierSummary; transactions: SupplierTransaction[] } | null>(null);
  const [search, setSearch] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Add Supplier modal
  const [addOpen, setAddOpen] = useState(false);
  const [sName, setSName] = useState("");
  const [sPhone, setSPhone] = useState("");
  const [sAddress, setSAddress] = useState("");
  const [sOpening, setSOpening] = useState("0");
  const [sNotes, setSNotes] = useState("");

  // Record purchase / payment modal
  const [txOpen, setTxOpen] = useState(false);
  const [txType, setTxType] = useState<"PURCHASE" | "PAYMENT">("PAYMENT");
  const [txAmount, setTxAmount] = useState("");
  const [txMethod, setTxMethod] = useState<"cash" | "upi" | "bank" | "credit" | "other">("cash");
  const [txDesc, setTxDesc] = useState("");

  const loadSuppliers = useCallback(async () => {
    try {
      const [dash, listRes] = await Promise.all([
        api.supplierDashboard(),
        api.listSuppliers(search),
      ]);
      setDashboard(dash);
      setSuppliers(listRes.suppliers);
      if (!selectedId && listRes.suppliers.length > 0) {
        setSelectedId(listRes.suppliers[0].id);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load suppliers.");
    }
  }, [search, selectedId]);

  useEffect(() => {
    loadSuppliers();
  }, [loadSuppliers]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    api
      .getSupplierDetail(selectedId, dateFrom, dateTo)
      .then(setDetail)
      .catch(() => setDetail(null));
  }, [selectedId, dateFrom, dateTo, suppliers]);

  async function handleCreateSupplier(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    try {
      const created = await api.createSupplier({
        name: sName,
        phone: sPhone,
        address: sAddress,
        opening_payable_rupees: sOpening || "0",
        notes: sNotes,
      });
      setAddOpen(false);
      setSName("");
      setSPhone("");
      setSAddress("");
      setSOpening("0");
      setSNotes("");
      setSelectedId(created.id);
      await loadSuppliers();
      onDataChanged();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create supplier.");
    }
  }

  async function handleRecordTx(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedId) return;
    setErrorMsg(null);
    try {
      await api.recordSupplierTx({
        supplier_id: selectedId,
        type: txType,
        amount_rupees: txAmount,
        payment_method: txType === "PURCHASE" ? "credit" : txMethod,
        description: txDesc,
      });
      setTxOpen(false);
      setTxAmount("");
      setTxDesc("");
      await loadSuppliers();
      onDataChanged();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to record supplier transaction.");
    }
  }

  return (
    <div className="space-y-6">
      {errorMsg && (
        <div className="flex items-center gap-2 rounded-xl border border-[#DC2626]/30 bg-[#FEF2F2] px-4 py-3 text-sm text-[#991B1B]">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Supplier KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <Card className="border-t-4 border-t-[#173D32]">
          <CardHeader className="pb-2">
            <CardDescription>Total Suppliers</CardDescription>
            <CardTitle className="font-heading text-2xl font-extrabold text-[#173D32]">
              {dashboard?.total_suppliers ?? 0}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-[#5E6862]">
            {dashboard?.pending_suppliers_count ?? 0} with pending payments
          </CardContent>
        </Card>
        <Card className="border-t-4 border-t-[#D9A65A]">
          <CardHeader className="pb-2">
            <CardDescription>Total Payables</CardDescription>
            <CardTitle className="font-heading tabular-nums text-2xl font-extrabold text-[#9C681B]">
              {formatCurrencyPaise(dashboard?.total_payables_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-[#5E6862]">Separate from customer dues</CardContent>
        </Card>
        <Card className="border-t-4 border-t-[#39785B]">
          <CardHeader className="pb-2">
            <CardDescription>Advance Paid</CardDescription>
            <CardTitle className="font-heading tabular-nums text-2xl font-extrabold text-[#265A42]">
              {formatCurrencyPaise(dashboard?.total_advance_paid_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-[#5E6862]">Supplier overpayments</CardContent>
        </Card>
        <Card className="border-t-4 border-t-[#39785B]">
          <CardHeader className="pb-2">
            <CardDescription>Payments Made Today</CardDescription>
            <CardTitle className="font-heading tabular-nums text-2xl font-extrabold text-[#173D32]">
              {formatCurrencyPaise(dashboard?.payments_today_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-[#5E6862]">Today's supplier payouts</CardContent>
        </Card>
        <Card className="border-t-4 border-t-[#173D32]">
          <CardHeader className="pb-2">
            <CardDescription>Purchases Today</CardDescription>
            <CardTitle className="font-heading tabular-nums text-2xl font-extrabold text-[#173D32]">
              {formatCurrencyPaise(dashboard?.purchases_today_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-[#5E6862]">Today's stock purchases</CardContent>
        </Card>
      </div>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="relative w-72">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[#748079]" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search supplier name or phone..."
            className="pl-9"
          />
        </div>
        <Button type="button" onClick={() => setAddOpen(true)}>
          <Plus className="h-4 w-4" />
          Add Supplier
        </Button>
      </div>

      {/* Master-Detail Split */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[360px_1fr]">
        <Card className="h-fit">
          <CardHeader className="border-b border-[#ECEAE0]">
            <CardTitle className="flex items-center gap-2 text-base">
              <Truck className="h-4 w-4 text-[#39785B]" />
              Suppliers ({suppliers.length})
            </CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {suppliers.length === 0 ? (
              <div className="py-10 text-center text-sm text-[#5E6862]">No suppliers yet.</div>
            ) : (
              <div className="max-h-[540px] divide-y divide-[#ECEAE0] overflow-y-auto">
                {suppliers.map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => setSelectedId(s.id)}
                    className={`flex w-full items-center justify-between gap-3 px-4 py-3.5 text-left cursor-pointer ${
                      s.id === selectedId ? "bg-[#173D32]/8 border-l-4 border-l-[#173D32]" : "hover:bg-[#FAF9F5]"
                    }`}
                  >
                    <div>
                      <div className="font-semibold text-[#173D32]">{s.name}</div>
                      <div className="text-xs text-[#5E6862]">{s.phone || "No phone"}</div>
                    </div>
                    <div className="text-right">
                      <div className="tabular-nums text-sm font-bold text-[#9C681B]">
                        {formatCurrencyPaise(s.payable_paise, uiLanguage)}
                      </div>
                      <Badge variant={s.payable_paise > 0 ? "amber" : s.advance_paid_paise > 0 ? "success" : "neutral"}>
                        {s.payable_paise > 0 ? "Payable" : s.advance_paid_paise > 0 ? "Advance" : "Settled"}
                      </Badge>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          {!detail ? (
            <CardContent className="py-16 text-center text-sm text-[#5E6862]">
              Select or add a supplier to view their ledger.
            </CardContent>
          ) : (
            <>
              <CardHeader className="border-b border-[#ECEAE0] bg-[#FAF9F5] rounded-t-xl">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <CardTitle className="text-xl">{detail.supplier.name}</CardTitle>
                    <CardDescription>
                      {detail.supplier.phone} {detail.supplier.address ? `• ${detail.supplier.address}` : ""}
                    </CardDescription>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        setTxType("PURCHASE");
                        setTxOpen(true);
                      }}
                    >
                      + Record Purchase
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => {
                        setTxType("PAYMENT");
                        setTxOpen(true);
                      }}
                    >
                      Pay Supplier
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() =>
                        window.open(
                          `/api/suppliers/${detail.supplier.id}/csv?date_from=${dateFrom}&date_to=${dateTo}`,
                          "_blank"
                        )
                      }
                    >
                      <Download className="h-3.5 w-3.5" /> CSV
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-4 pt-5">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="rounded-xl border border-[#D9A65A]/60 bg-[#FFFDF8] p-4">
                    <div className="text-xs font-semibold text-[#8A5A12]">Payable Balance</div>
                    <div className="font-heading tabular-nums mt-1 text-2xl font-extrabold text-[#173D32]">
                      {formatCurrencyPaise(detail.supplier.payable_paise, uiLanguage)}
                    </div>
                  </div>
                  <div className="rounded-xl border border-[#39785B]/50 bg-[#F0F7F3] p-4">
                    <div className="text-xs font-semibold text-[#265A42]">Advance Paid to Supplier</div>
                    <div className="font-heading tabular-nums mt-1 text-2xl font-extrabold text-[#265A42]">
                      {formatCurrencyPaise(detail.supplier.advance_paid_paise, uiLanguage)}
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="font-semibold text-[#5E6862]">Filter Dates:</span>
                  <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="w-40 h-8" />
                  <span>to</span>
                  <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="w-40 h-8" />
                </div>

                <div className="overflow-x-auto rounded-lg border border-[#E2DFD2]">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-[#FAF9F5] font-semibold text-[#5E6862]">
                      <tr>
                        <th className="px-4 py-2.5">Date</th>
                        <th className="px-4 py-2.5">Type</th>
                        <th className="px-4 py-2.5 text-right">Amount</th>
                        <th className="px-4 py-2.5 text-right">Running Payable</th>
                        <th className="px-4 py-2.5">Description</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#ECEAE0]">
                      {detail.transactions.map((t) => (
                        <tr key={t.id}>
                          <td className="px-4 py-2.5 text-[#5E6862]">
                            {formatUtcTimestamp(t.created_at, uiLanguage)}
                          </td>
                          <td className="px-4 py-2.5">
                            <Badge variant={t.type === "PAYMENT" ? "success" : "amber"}>{t.type}</Badge>
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right font-semibold">
                            {formatCurrencyPaise(t.amount_paise, uiLanguage)}
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right font-bold text-[#173D32]">
                            {formatCurrencyPaise(t.resulting_payable_paise, uiLanguage)}
                          </td>
                          <td className="px-4 py-2.5 text-[#5E6862]">{t.description || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </CardContent>
            </>
          )}
        </Card>
      </div>

      {/* Add Supplier Dialog */}
      <Dialog open={addOpen} onOpenChange={setAddOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add New Supplier</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleCreateSupplier} className="space-y-3">
            <Input value={sName} onChange={(e) => setSName(e.target.value)} placeholder="Supplier Name" required />
            <Input value={sPhone} onChange={(e) => setSPhone(e.target.value)} placeholder="Phone Number" />
            <Input value={sAddress} onChange={(e) => setSAddress(e.target.value)} placeholder="Address" />
            <Input type="number" step="0.01" min="0" value={sOpening} onChange={(e) => setSOpening(e.target.value)} placeholder="Opening Payable (₹)" />
            <Input value={sNotes} onChange={(e) => setSNotes(e.target.value)} placeholder="Notes" />
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setAddOpen(false)}>Cancel</Button>
              <Button type="submit">Create Supplier</Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Supplier Transaction Dialog */}
      <Dialog open={txOpen} onOpenChange={setTxOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {txType === "PAYMENT" ? "Record Supplier Payment" : "Record Supplier Purchase"}
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={handleRecordTx} className="space-y-3">
            <Input
              type="number"
              step="0.01"
              min="0.01"
              value={txAmount}
              onChange={(e) => setTxAmount(e.target.value)}
              placeholder="Amount (₹)"
              required
            />
            {txType === "PAYMENT" && (
              <select
                value={txMethod}
                onChange={(e) => setTxMethod(e.target.value as "cash" | "upi" | "bank" | "credit" | "other")}
                className="h-10 w-full rounded-lg border border-[#D5D1C3] bg-white px-3 text-sm"
              >
                <option value="cash">Cash</option>
                <option value="upi">UPI</option>
                <option value="bank">Bank</option>
                <option value="other">Other</option>
              </select>
            )}
            <Input value={txDesc} onChange={(e) => setTxDesc(e.target.value)} placeholder="Description / Bill Ref" />
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setTxOpen(false)}>Cancel</Button>
              <Button type="submit">Save Transaction</Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
