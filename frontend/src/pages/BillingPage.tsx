import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileText,
  Plus,
  Printer,
  ReceiptText,
  Search,
  Share2,
  Trash2,
} from "lucide-react";
import type { UiLanguage } from "@/i18n";
import {
  api,
  type CustomerSummary,
  type InvoiceRecord,
  type ProductItem,
  type ShopSettings,
  type SupplierSummary,
} from "@/lib/api";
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

interface BillingPageProps {
  uiLanguage: UiLanguage;
  settings: ShopSettings;
  customers: CustomerSummary[];
  onDataChanged: () => void;
}

interface DraftLine {
  product_id: string;
  item_name: string;
  unit: string;
  quantity: string;
  unit_price_rupees: string;
  discount_rupees: string;
  gst_percent: number;
}

export function BillingPage({
  uiLanguage,
  settings,
  customers,
  onDataChanged,
}: BillingPageProps) {
  const [invoices, setInvoices] = useState<InvoiceRecord[]>([]);
  const [products, setProducts] = useState<ProductItem[]>([]);
  const [suppliers, setSuppliers] = useState<SupplierSummary[]>([]);
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Invoice composer dialog
  const [composerOpen, setComposerOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [invType, setInvType] = useState<"SALE" | "PURCHASE" | "EXPENSE">("SALE");
  const [invDate, setInvDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [customerId, setCustomerId] = useState<string>("");
  const [supplierId, setSupplierId] = useState<string>("");
  const [partyName, setPartyName] = useState("");
  const [partyPhone, setPartyPhone] = useState("");
  const [isGst, setIsGst] = useState(false);
  const [supplyType, setSupplyType] = useState<"INTRA_STATE" | "INTER_STATE">("INTRA_STATE");
  const [pricingMode, setPricingMode] = useState<"EXCLUSIVE" | "INCLUSIVE">("EXCLUSIVE");
  const [invDiscount, setInvDiscount] = useState("0");
  const [paymentMethod, setPaymentMethod] = useState<"cash" | "upi" | "bank" | "credit" | "other">("cash");
  const [paidRupees, setPaidRupees] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<DraftLine[]>([
    { product_id: "", item_name: "", unit: "piece", quantity: "1", unit_price_rupees: "0", discount_rupees: "0", gst_percent: 0 },
  ]);
  const [saving, setSaving] = useState(false);

  // View / Share modal
  const [viewInv, setViewInv] = useState<(InvoiceRecord & { whatsapp_summary?: string }) | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [invRes, prodRes, suppRes] = await Promise.all([
        api.listInvoices({ q: search, invoiceType: typeFilter, paymentStatus: statusFilter }),
        api.listProducts(),
        api.listSuppliers(),
      ]);
      setInvoices(invRes.invoices);
      setProducts(prodRes.products);
      setSuppliers(suppRes.suppliers);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load invoices.");
    } finally {
      setLoading(false);
    }
  }, [search, typeFilter, statusFilter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  function openNewComposer() {
    setEditingId(null);
    setInvType("SALE");
    setInvDate(new Date().toISOString().slice(0, 10));
    setCustomerId("");
    setSupplierId("");
    setPartyName("");
    setPartyPhone("");
    setIsGst(Boolean(settings.gst_registered));
    setSupplyType("INTRA_STATE");
    setPricingMode("EXCLUSIVE");
    setInvDiscount("0");
    setPaymentMethod("cash");
    setPaidRupees("");
    setNotes("");
    setLines([
      { product_id: "", item_name: "", unit: "piece", quantity: "1", unit_price_rupees: "0", discount_rupees: "0", gst_percent: 0 },
    ]);
    setComposerOpen(true);
  }

  function openEditDraft(inv: InvoiceRecord) {
    setEditingId(inv.id);
    setInvType(inv.invoice_type);
    setInvDate(inv.invoice_date);
    setCustomerId(inv.customer_id ? String(inv.customer_id) : "");
    setSupplierId(inv.supplier_id ? String(inv.supplier_id) : "");
    setPartyName(inv.party_name);
    setPartyPhone(inv.party_phone);
    setIsGst(inv.is_gst_invoice);
    setSupplyType(inv.supply_type);
    setPricingMode(inv.pricing_mode);
    setInvDiscount(String(inv.discount_paise / 100));
    setPaymentMethod(inv.payment_method);
    setPaidRupees(String(inv.paid_paise / 100));
    setNotes(inv.notes);
    setLines(
      inv.items.map((it) => ({
        product_id: it.product_id ? String(it.product_id) : "",
        item_name: it.item_name,
        unit: it.unit,
        quantity: String(it.quantity),
        unit_price_rupees: String(it.unit_price_paise / 100),
        discount_rupees: String(it.discount_paise / 100),
        gst_percent: it.gst_percent,
      }))
    );
    setComposerOpen(true);
  }

  function handleProductSelect(idx: number, prodIdStr: string) {
    const prod = products.find((p) => String(p.id) === prodIdStr);
    setLines((prev) =>
      prev.map((l, i) => {
        if (i !== idx) return l;
        if (!prod) return { ...l, product_id: "" };
        const pricePaise =
          invType === "PURCHASE" ? prod.purchase_price_paise : prod.selling_price_paise;
        return {
          ...l,
          product_id: prodIdStr,
          item_name: prod.name,
          unit: prod.unit,
          unit_price_rupees: String(pricePaise / 100),
          gst_percent: prod.gst_percent,
        };
      })
    );
  }

  async function saveInvoice(confirmNow: boolean) {
    setErrorMsg(null);
    setSaving(true);
    try {
      const payload = {
        invoice_type: invType,
        invoice_date: invDate,
        customer_id: customerId ? Number(customerId) : null,
        supplier_id: supplierId ? Number(supplierId) : null,
        party_name: partyName,
        party_phone: partyPhone,
        is_gst_invoice: isGst,
        supply_type: supplyType,
        pricing_mode: pricingMode,
        invoice_discount_rupees: invDiscount || "0",
        paid_rupees: paidRupees === "" ? null : paidRupees,
        payment_method: paymentMethod,
        notes,
        confirm_immediately: confirmNow && !editingId,
        items: lines.map((l) => ({
          product_id: l.product_id ? Number(l.product_id) : null,
          item_name: l.item_name,
          unit: l.unit,
          quantity: l.quantity,
          unit_price_rupees: l.unit_price_rupees,
          discount_rupees: l.discount_rupees || "0",
          gst_percent: l.gst_percent,
        })),
      };
      let saved: InvoiceRecord;
      if (editingId) {
        saved = await api.updateInvoice(editingId, payload);
        if (confirmNow) {
          saved = await api.confirmInvoice(saved.id);
        }
      } else {
        saved = await api.createInvoice(payload);
      }
      setComposerOpen(false);
      await loadData();
      onDataChanged();
      const detail = await api.getInvoice(saved.id);
      setViewInv(detail);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not save invoice.");
    } finally {
      setSaving(false);
    }
  }

  async function handleConfirmExisting(id: number) {
    setErrorMsg(null);
    try {
      await api.confirmInvoice(id);
      await loadData();
      onDataChanged();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Confirmation failed.");
    }
  }

  return (
    <div className="space-y-5">
      {errorMsg && (
        <div className="flex items-center gap-2 rounded-xl border border-[#DC2626]/30 bg-[#FEF2F2] px-4 py-3 text-sm text-[#991B1B]">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative w-64">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[#748079]" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Invoice no or party..."
              className="pl-9"
            />
          </div>
          <select
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="h-10 rounded-lg border border-[#D5D1C3] bg-white px-3 text-sm"
          >
            <option value="all">All Types</option>
            <option value="SALE">Sale Invoices</option>
            <option value="PURCHASE">Purchase Invoices</option>
            <option value="EXPENSE">Expense Bills</option>
          </select>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="h-10 rounded-lg border border-[#D5D1C3] bg-white px-3 text-sm"
          >
            <option value="all">All Payment Status</option>
            <option value="PAID">Paid</option>
            <option value="PARTIAL">Partially Paid</option>
            <option value="UNPAID">Unpaid</option>
          </select>
        </div>

        <Button type="button" onClick={openNewComposer}>
          <Plus className="h-4 w-4" />
          Create Invoice
        </Button>
      </div>

      {/* Invoice List */}
      <Card>
        <CardHeader className="border-b border-[#ECEAE0]">
          <CardTitle className="flex items-center gap-2 text-base">
            <ReceiptText className="h-4 w-4 text-[#39785B]" />
            Invoices & Bills ({invoices.length})
          </CardTitle>
          <CardDescription>
            {settings.gst_registered
              ? `GST Registered${settings.gstin ? ` • GSTIN: ${settings.gstin}` : ""}`
              : "Non-GST Shop Mode (Enable GST registration in Settings for GST Sale Invoices)"}
          </CardDescription>
        </CardHeader>
        <CardContent className="p-0">
          {loading ? (
            <div className="py-10 text-center text-sm text-[#5E6862]">Loading invoices...</div>
          ) : invoices.length === 0 ? (
            <div className="py-12 text-center text-sm text-[#5E6862]">
              No invoices yet. Click "Create Invoice" to generate your first bill.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-sm">
                <thead className="bg-[#FAF9F5] text-xs font-semibold text-[#5E6862]">
                  <tr>
                    <th className="px-4 py-3">Invoice No / Date</th>
                    <th className="px-4 py-3">Type</th>
                    <th className="px-4 py-3">Party</th>
                    <th className="px-4 py-3 text-right">GST</th>
                    <th className="px-4 py-3 text-right">Grand Total</th>
                    <th className="px-4 py-3">Payment</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#ECEAE0] bg-white">
                  {invoices.map((inv) => (
                    <tr key={inv.id} className="hover:bg-[#FAF9F5]">
                      <td className="px-4 py-3">
                        <div className="font-semibold text-[#173D32]">{inv.invoice_number}</div>
                        <div className="text-xs text-[#6B746F]">{inv.invoice_date}</div>
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant={inv.invoice_type === "SALE" ? "success" : inv.invoice_type === "PURCHASE" ? "amber" : "neutral"}>
                          {inv.invoice_type}
                        </Badge>
                      </td>
                      <td className="px-4 py-3">{inv.party_name || "Walk-in"}</td>
                      <td className="tabular-nums px-4 py-3 text-right text-xs">
                        {inv.is_gst_invoice
                          ? formatCurrencyPaise(inv.gst_total_paise, uiLanguage)
                          : "Non-GST"}
                      </td>
                      <td className="tabular-nums px-4 py-3 text-right font-bold text-[#173D32]">
                        {formatCurrencyPaise(inv.grand_total_paise, uiLanguage)}
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant={inv.payment_status === "PAID" ? "success" : inv.payment_status === "PARTIAL" ? "amber" : "danger"}>
                          {inv.payment_status}
                        </Badge>
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant={inv.status === "CONFIRMED" ? "success" : "neutral"}>
                          {inv.status}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {inv.status === "DRAFT" && (
                            <>
                              <Button type="button" size="sm" variant="outline" onClick={() => openEditDraft(inv)}>
                                Edit
                              </Button>
                              <Button type="button" size="sm" onClick={() => handleConfirmExisting(inv.id)}>
                                <CheckCircle2 className="h-3.5 w-3.5" />
                                Confirm
                              </Button>
                            </>
                          )}
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={async () => setViewInv(await api.getInvoice(inv.id))}
                          >
                            <FileText className="h-3.5 w-3.5" />
                            View
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Invoice Composer Dialog */}
      <Dialog open={composerOpen} onOpenChange={setComposerOpen}>
        <DialogContent className="max-w-3xl max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{editingId ? "Edit Draft Invoice" : "Create New Invoice"}</DialogTitle>
          </DialogHeader>
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Invoice Type</label>
                <select
                  value={invType}
                  onChange={(e) => setInvType(e.target.value as "SALE" | "PURCHASE" | "EXPENSE")}
                  className="h-10 w-full rounded-lg border border-[#D5D1C3] bg-white px-2 text-sm"
                >
                  <option value="SALE">Sale Invoice</option>
                  <option value="PURCHASE">Purchase Invoice</option>
                  <option value="EXPENSE">Expense Bill</option>
                </select>
              </div>
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Invoice Date</label>
                <Input type="date" value={invDate} onChange={(e) => setInvDate(e.target.value)} />
              </div>
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Payment Method</label>
                <select
                  value={paymentMethod}
                  onChange={(e) => setPaymentMethod(e.target.value as "cash" | "upi" | "bank" | "credit" | "other")}
                  className="h-10 w-full rounded-lg border border-[#D5D1C3] bg-white px-2 text-sm"
                >
                  <option value="cash">Cash</option>
                  <option value="upi">UPI</option>
                  <option value="bank">Bank Transfer</option>
                  <option value="credit">Credit (Udhar)</option>
                  <option value="other">Other</option>
                </select>
              </div>
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Paid Now (₹)</label>
                <Input
                  type="number"
                  step="0.01"
                  min="0"
                  value={paidRupees}
                  onChange={(e) => setPaidRupees(e.target.value)}
                  placeholder={paymentMethod === "credit" ? "0.00" : "Full total"}
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              {invType === "SALE" && (
                <div>
                  <label className="text-xs font-semibold text-[#5E6862]">Customer (optional)</label>
                  <select
                    value={customerId}
                    onChange={(e) => {
                      const cid = e.target.value;
                      setCustomerId(cid);
                      const c = customers.find((x) => String(x.id) === cid);
                      if (c) setPartyName(c.name);
                    }}
                    className="h-10 w-full rounded-lg border border-[#D5D1C3] bg-white px-2 text-sm"
                  >
                    <option value="">Walk-in / Custom Name</option>
                    {customers.map((c) => (
                      <option key={c.id} value={c.id}>{c.name}</option>
                    ))}
                  </select>
                </div>
              )}
              {invType === "PURCHASE" && (
                <div>
                  <label className="text-xs font-semibold text-[#5E6862]">Supplier (optional)</label>
                  <select
                    value={supplierId}
                    onChange={(e) => {
                      const sid = e.target.value;
                      setSupplierId(sid);
                      const s = suppliers.find((x) => String(x.id) === sid);
                      if (s) {
                        setPartyName(s.name);
                        setPartyPhone(s.phone);
                      }
                    }}
                    className="h-10 w-full rounded-lg border border-[#D5D1C3] bg-white px-2 text-sm"
                  >
                    <option value="">Select Supplier</option>
                    {suppliers.map((s) => (
                      <option key={s.id} value={s.id}>{s.name}</option>
                    ))}
                  </select>
                </div>
              )}
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Party / Expense Title</label>
                <Input value={partyName} onChange={(e) => setPartyName(e.target.value)} placeholder="Customer / Supplier / Expense" />
              </div>
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Phone Number</label>
                <Input value={partyPhone} onChange={(e) => setPartyPhone(e.target.value)} placeholder="10-digit WhatsApp number" />
              </div>
            </div>

            {/* GST Options */}
            <div className="flex flex-wrap items-center gap-4 rounded-lg border border-[#E2DFD2] bg-[#FAF9F5] p-3 text-xs">
              <label className="flex items-center gap-2 font-semibold text-[#173D32] cursor-pointer">
                <input
                  type="checkbox"
                  checked={isGst}
                  onChange={(e) => setIsGst(e.target.checked)}
                  className="h-4 w-4 accent-[#173D32]"
                />
                GST Invoice
              </label>
              {isGst && (
                <>
                  <select
                    value={supplyType}
                    onChange={(e) => setSupplyType(e.target.value as "INTRA_STATE" | "INTER_STATE")}
                    className="h-8 rounded border border-[#D5D1C3] bg-white px-2"
                  >
                    <option value="INTRA_STATE">Intra-State (CGST + SGST)</option>
                    <option value="INTER_STATE">Inter-State (IGST)</option>
                  </select>
                  <select
                    value={pricingMode}
                    onChange={(e) => setPricingMode(e.target.value as "EXCLUSIVE" | "INCLUSIVE")}
                    className="h-8 rounded border border-[#D5D1C3] bg-white px-2"
                  >
                    <option value="EXCLUSIVE">GST Exclusive</option>
                    <option value="INCLUSIVE">GST Inclusive</option>
                  </select>
                </>
              )}
            </div>

            {/* Items */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-[#173D32]">Line Items</span>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    setLines((prev) => [
                      ...prev,
                      { product_id: "", item_name: "", unit: "piece", quantity: "1", unit_price_rupees: "0", discount_rupees: "0", gst_percent: 0 },
                    ])
                  }
                >
                  <Plus className="h-3.5 w-3.5" /> Add Item
                </Button>
              </div>
              {lines.map((line, idx) => (
                <div key={idx} className="grid grid-cols-12 gap-2 items-center rounded-lg border border-[#E2DFD2] p-2">
                  {invType !== "EXPENSE" && (
                    <select
                      value={line.product_id}
                      onChange={(e) => handleProductSelect(idx, e.target.value)}
                      className="col-span-3 h-9 rounded border border-[#D5D1C3] bg-white px-2 text-xs"
                    >
                      <option value="">Custom Item</option>
                      {products.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.stock_qty_display} {p.unit})
                        </option>
                      ))}
                    </select>
                  )}
                  <Input
                    className={invType !== "EXPENSE" ? "col-span-3" : "col-span-5"}
                    value={line.item_name}
                    onChange={(e) =>
                      setLines((prev) => prev.map((x, i) => (i === idx ? { ...x, item_name: e.target.value } : x)))
                    }
                    placeholder="Item name"
                    required
                  />
                  <Input
                    className="col-span-2"
                    type="number"
                    step="0.001"
                    min="0.001"
                    value={line.quantity}
                    onChange={(e) =>
                      setLines((prev) => prev.map((x, i) => (i === idx ? { ...x, quantity: e.target.value } : x)))
                    }
                    placeholder="Qty"
                  />
                  <Input
                    className="col-span-2"
                    type="number"
                    step="0.01"
                    min="0"
                    value={line.unit_price_rupees}
                    onChange={(e) =>
                      setLines((prev) => prev.map((x, i) => (i === idx ? { ...x, unit_price_rupees: e.target.value } : x)))
                    }
                    placeholder="Rate ₹"
                  />
                  <select
                    className="col-span-1 h-9 rounded border border-[#D5D1C3] bg-white px-1 text-xs"
                    value={line.gst_percent}
                    disabled={!isGst}
                    onChange={(e) =>
                      setLines((prev) => prev.map((x, i) => (i === idx ? { ...x, gst_percent: Number(e.target.value) } : x)))
                    }
                  >
                    {[0, 5, 12, 18, 28].map((g) => (
                      <option key={g} value={g}>{g}%</option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={lines.length === 1}
                    onClick={() => setLines((prev) => prev.filter((_, i) => i !== idx))}
                    className="col-span-1 flex justify-center text-[#7A847E] hover:text-[#B91C1C] cursor-pointer disabled:opacity-40"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              ))}
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Invoice Discount (₹)</label>
                <Input type="number" step="0.01" min="0" value={invDiscount} onChange={(e) => setInvDiscount(e.target.value)} />
              </div>
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Notes</label>
                <Input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Optional remarks" />
              </div>
            </div>

            <div className="flex flex-wrap justify-end gap-2 border-t border-[#ECEAE0] pt-3">
              <Button type="button" variant="outline" onClick={() => setComposerOpen(false)}>Cancel</Button>
              <Button type="button" variant="outline" disabled={saving} onClick={() => saveInvoice(false)}>
                Save Draft
              </Button>
              <Button type="button" disabled={saving} onClick={() => saveInvoice(true)}>
                <CheckCircle2 className="h-4 w-4" />
                {saving ? "Saving..." : "Confirm & Post Invoice"}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>

      {/* Invoice View / Print / Download / WhatsApp Modal */}
      <Dialog open={viewInv !== null} onOpenChange={(o) => !o && setViewInv(null)}>
        <DialogContent className="max-w-2xl">
          {viewInv && (
            <>
              <DialogHeader>
                <DialogTitle>
                  {viewInv.invoice_number} — {viewInv.invoice_type} ({viewInv.status})
                </DialogTitle>
              </DialogHeader>
              <div className="space-y-4 text-sm">
                <div className="flex flex-wrap justify-between gap-2 rounded-lg bg-[#FAF9F5] p-3 text-xs">
                  <div>
                    <div><strong>Party:</strong> {viewInv.party_name || "Walk-in"}</div>
                    <div><strong>Date:</strong> {viewInv.invoice_date}</div>
                  </div>
                  <div className="text-right">
                    <div><strong>Grand Total:</strong> {formatCurrencyPaise(viewInv.grand_total_paise, uiLanguage)}</div>
                    <div><strong>Paid:</strong> {formatCurrencyPaise(viewInv.paid_paise, uiLanguage)} | <strong>Due:</strong> {formatCurrencyPaise(viewInv.balance_due_paise, uiLanguage)}</div>
                  </div>
                </div>
                <div className="overflow-x-auto rounded-lg border border-[#E2DFD2]">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-[#FAF9F5]">
                      <tr>
                        <th className="px-3 py-2">Item</th>
                        <th className="px-3 py-2">Qty</th>
                        <th className="px-3 py-2 text-right">Rate</th>
                        <th className="px-3 py-2 text-right">GST</th>
                        <th className="px-3 py-2 text-right">Total</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#ECEAE0]">
                      {viewInv.items.map((it) => (
                        <tr key={it.id}>
                          <td className="px-3 py-2">{it.item_name}</td>
                          <td className="px-3 py-2">{it.quantity_display} {it.unit}</td>
                          <td className="px-3 py-2 text-right">{formatCurrencyPaise(it.unit_price_paise, uiLanguage)}</td>
                          <td className="px-3 py-2 text-right">{it.gst_percent}%</td>
                          <td className="px-3 py-2 text-right font-semibold">{formatCurrencyPaise(it.line_total_paise, uiLanguage)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="flex flex-wrap justify-end gap-2">
                  <Button type="button" size="sm" variant="outline" onClick={() => window.open(`/api/invoices/${viewInv.id}/html`, "_blank")}>
                    <Printer className="h-3.5 w-3.5" /> Print / HTML
                  </Button>
                  <Button type="button" size="sm" variant="outline" onClick={() => window.open(`/api/invoices/${viewInv.id}/pdf`, "_blank")}>
                    <Download className="h-3.5 w-3.5" /> Download PDF
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => {
                      const text = encodeURIComponent(viewInv.whatsapp_summary || viewInv.invoice_number);
                      const digits = viewInv.party_phone.replace(/\D/g, "");
                      const prefix = digits.length === 10 ? `91${digits}` : digits;
                      window.open(`https://wa.me/${prefix}?text=${text}`, "_blank", "noopener,noreferrer");
                    }}
                  >
                    <Share2 className="h-3.5 w-3.5" /> WhatsApp Share
                  </Button>
                </div>
              </div>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
