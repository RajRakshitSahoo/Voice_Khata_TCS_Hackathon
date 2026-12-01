import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowDownCircle,
  ArrowUpCircle,
  Package,
  Plus,
  Search,
  SlidersHorizontal,
  Trash2,
} from "lucide-react";
import type { UiLanguage } from "@/i18n";
import {
  api,
  type InventoryDashboardData,
  type InventoryMovement,
  type ProductItem,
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

interface InventoryPageProps {
  uiLanguage: UiLanguage;
  onDataChanged?: () => void;
}

const UNITS = ["piece", "kg", "gram", "litre", "ml", "packet", "box", "dozen", "bottle", "bag"];
const GST_RATES = [0, 5, 12, 18, 28];

export function InventoryPage({ uiLanguage, onDataChanged }: InventoryPageProps) {
  const [dashboard, setDashboard] = useState<InventoryDashboardData | null>(null);
  const [products, setProducts] = useState<ProductItem[]>([]);
  const [movements, setMovements] = useState<InventoryMovement[]>([]);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const [stockFilter, setStockFilter] = useState<"all" | "low" | "out">("all");
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Add / Edit Product dialog
  const [prodDialogOpen, setProdDialogOpen] = useState(false);
  const [editingProduct, setEditingProduct] = useState<ProductItem | null>(null);
  const [formName, setFormName] = useState("");
  const [formSku, setFormSku] = useState("");
  const [formCategory, setFormCategory] = useState("General");
  const [formUnit, setFormUnit] = useState("piece");
  const [formPurchase, setFormPurchase] = useState("0");
  const [formSelling, setFormSelling] = useState("0");
  const [formInitialStock, setFormInitialStock] = useState("0");
  const [formThreshold, setFormThreshold] = useState("5");
  const [formGst, setFormGst] = useState(0);
  const [savingProd, setSavingProd] = useState(false);

  // Stock Movement dialog
  const [stockDialogProd, setStockDialogProd] = useState<ProductItem | null>(null);
  const [moveType, setMoveType] = useState<"STOCK_IN" | "STOCK_OUT" | "ADJUSTMENT">("STOCK_IN");
  const [moveQty, setMoveQty] = useState("");
  const [moveNote, setMoveNote] = useState("");
  const [savingMove, setSavingMove] = useState(false);

  const loadInventory = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [dash, prodRes, movRes] = await Promise.all([
        api.inventoryDashboard(),
        api.listProducts({ q: search, category, stockFilter }),
        api.listMovements(),
      ]);
      setDashboard(dash);
      setProducts(prodRes.products);
      setMovements(movRes.movements);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load inventory.");
    } finally {
      setLoading(false);
    }
  }, [search, category, stockFilter]);

  useEffect(() => {
    loadInventory();
  }, [loadInventory]);

  function openAddDialog() {
    setEditingProduct(null);
    setFormName("");
    setFormSku("");
    setFormCategory("General");
    setFormUnit("piece");
    setFormPurchase("0");
    setFormSelling("0");
    setFormInitialStock("0");
    setFormThreshold("5");
    setFormGst(0);
    setProdDialogOpen(true);
  }

  function openEditDialog(p: ProductItem) {
    setEditingProduct(p);
    setFormName(p.name);
    setFormSku(p.sku);
    setFormCategory(p.category);
    setFormUnit(p.unit);
    setFormPurchase(String(p.purchase_price_paise / 100));
    setFormSelling(String(p.selling_price_paise / 100));
    setFormThreshold(String(p.low_stock_threshold_qty));
    setFormGst(p.gst_percent);
    setProdDialogOpen(true);
  }

  async function handleSaveProduct(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setSavingProd(true);
    try {
      if (editingProduct) {
        await api.updateProduct(editingProduct.id, {
          name: formName,
          sku: formSku,
          category: formCategory,
          unit: formUnit,
          purchase_price_rupees: formPurchase,
          selling_price_rupees: formSelling,
          low_stock_threshold: formThreshold,
          gst_percent: formGst,
        });
      } else {
        await api.createProduct({
          name: formName,
          sku: formSku,
          category: formCategory,
          unit: formUnit,
          purchase_price_rupees: formPurchase,
          selling_price_rupees: formSelling,
          initial_stock: formInitialStock,
          low_stock_threshold: formThreshold,
          gst_percent: formGst,
        });
      }
      setProdDialogOpen(false);
      await loadInventory();
      onDataChanged?.();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not save product.");
    } finally {
      setSavingProd(false);
    }
  }

  async function handleDeleteProduct(p: ProductItem) {
    setErrorMsg(null);
    try {
      await api.deleteProduct(p.id);
      await loadInventory();
      onDataChanged?.();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not delete product.");
    }
  }

  async function handleSubmitStock(e: React.FormEvent) {
    e.preventDefault();
    if (!stockDialogProd) return;
    setErrorMsg(null);
    setSavingMove(true);
    try {
      await api.recordStock(stockDialogProd.id, {
        movement_type: moveType,
        quantity: moveQty,
        note: moveNote,
      });
      setStockDialogProd(null);
      setMoveQty("");
      setMoveNote("");
      await loadInventory();
      onDataChanged?.();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Stock update failed.");
    } finally {
      setSavingMove(false);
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

      {/* Inventory KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <Card className="border-t-4 border-t-[#173D32]">
          <CardHeader className="pb-2">
            <CardDescription>Total Products</CardDescription>
            <CardTitle className="font-heading text-2xl font-extrabold text-[#173D32]">
              {dashboard?.total_products ?? 0}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-[#5E6862]">
            Qty: {dashboard?.total_quantity_display ?? "0"} units
          </CardContent>
        </Card>

        <Card className="border-t-4 border-t-[#39785B]">
          <CardHeader className="pb-2">
            <CardDescription>Purchase Value</CardDescription>
            <CardTitle className="font-heading tabular-nums text-2xl font-extrabold text-[#173D32]">
              {formatCurrencyPaise(dashboard?.purchase_value_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-[#5E6862]">Estimated cost value</CardContent>
        </Card>

        <Card className="border-t-4 border-t-[#39785B]">
          <CardHeader className="pb-2">
            <CardDescription>Selling Value</CardDescription>
            <CardTitle className="font-heading tabular-nums text-2xl font-extrabold text-[#265A42]">
              {formatCurrencyPaise(dashboard?.selling_value_paise ?? 0, uiLanguage)}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-[#5E6862]">Estimated retail value</CardContent>
        </Card>

        <Card className="border-t-4 border-t-[#D9A65A]">
          <CardHeader className="pb-2">
            <CardDescription>Low-Stock Items</CardDescription>
            <CardTitle className="font-heading text-2xl font-extrabold text-[#9C681B]">
              {dashboard?.low_stock_count ?? 0}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-[#5E6862]">At or below threshold</CardContent>
        </Card>

        <Card className="border-t-4 border-t-[#B91C1C]">
          <CardHeader className="pb-2">
            <CardDescription>Out-of-Stock</CardDescription>
            <CardTitle className="font-heading text-2xl font-extrabold text-[#991B1B]">
              {dashboard?.out_of_stock_count ?? 0}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-[#5E6862]">Needs restocking</CardContent>
        </Card>
      </div>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative w-64">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[#748079]" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search name or SKU..."
              className="pl-9"
            />
          </div>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="h-10 rounded-lg border border-[#D5D1C3] bg-white px-3 text-sm text-[#282E2B]"
          >
            <option value="all">All Categories</option>
            {(dashboard?.categories ?? []).map((cat) => (
              <option key={cat} value={cat}>
                {cat}
              </option>
            ))}
          </select>
          <div className="flex items-center gap-1 rounded-lg border border-[#D5D1C3] bg-white p-1">
            {(["all", "low", "out"] as const).map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setStockFilter(f)}
                className={`rounded-md px-3 py-1 text-xs font-semibold cursor-pointer ${
                  stockFilter === f
                    ? "bg-[#173D32] text-white"
                    : "text-[#5E6862] hover:bg-[#F6F5EF]"
                }`}
              >
                {f === "all" ? "All" : f === "low" ? "Low Stock" : "Out of Stock"}
              </button>
            ))}
          </div>
        </div>

        <Button type="button" onClick={openAddDialog}>
          <Plus className="h-4 w-4" />
          Add Product
        </Button>
      </div>

      {/* Product Catalog Table */}
      <Card>
        <CardHeader className="border-b border-[#ECEAE0]">
          <CardTitle className="flex items-center gap-2 text-base">
            <Package className="h-4 w-4 text-[#39785B]" />
            Product Catalog ({products.length})
          </CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          {loading ? (
            <div className="py-10 text-center text-sm text-[#5E6862]">Loading inventory...</div>
          ) : products.length === 0 ? (
            <div className="py-12 text-center text-sm text-[#5E6862]">
              No products found. Click "Add Product" to start tracking stock.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-sm">
                <thead className="bg-[#FAF9F5] text-xs font-semibold text-[#5E6862]">
                  <tr>
                    <th className="px-4 py-3">Product / SKU</th>
                    <th className="px-4 py-3">Category</th>
                    <th className="px-4 py-3 text-right">Purchase</th>
                    <th className="px-4 py-3 text-right">Selling</th>
                    <th className="px-4 py-3 text-right">GST</th>
                    <th className="px-4 py-3 text-right">Stock</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#ECEAE0] bg-white">
                  {products.map((p) => (
                    <tr key={p.id} className="hover:bg-[#FAF9F5]">
                      <td className="px-4 py-3">
                        <div className="font-semibold text-[#173D32]">{p.name}</div>
                        <div className="text-xs text-[#6B746F]">{p.sku}</div>
                      </td>
                      <td className="px-4 py-3 text-xs text-[#4E5752]">{p.category}</td>
                      <td className="tabular-nums px-4 py-3 text-right">
                        {formatCurrencyPaise(p.purchase_price_paise, uiLanguage)}
                      </td>
                      <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#173D32]">
                        {formatCurrencyPaise(p.selling_price_paise, uiLanguage)}
                      </td>
                      <td className="px-4 py-3 text-right text-xs">{p.gst_percent}%</td>
                      <td className="tabular-nums px-4 py-3 text-right font-bold">
                        {p.stock_qty_display} {p.unit}
                      </td>
                      <td className="px-4 py-3">
                        <Badge
                          variant={
                            p.is_out_of_stock
                              ? "danger"
                              : p.is_low_stock
                              ? "amber"
                              : "success"
                          }
                        >
                          {p.is_out_of_stock
                            ? "Out of Stock"
                            : p.is_low_stock
                            ? "Low Stock"
                            : "In Stock"}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => {
                              setStockDialogProd(p);
                              setMoveType("STOCK_IN");
                              setMoveQty("");
                              setMoveNote("");
                            }}
                          >
                            <ArrowUpCircle className="h-3.5 w-3.5 text-[#39785B]" />
                            Stock
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => openEditDialog(p)}
                          >
                            <SlidersHorizontal className="h-3.5 w-3.5" />
                            Edit
                          </Button>
                          <button
                            type="button"
                            onClick={() => handleDeleteProduct(p)}
                            className="rounded-md p-1.5 text-[#7A847E] hover:bg-[#FEF2F2] hover:text-[#B91C1C] cursor-pointer"
                            aria-label={`Delete ${p.name}`}
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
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

      {/* Recent Stock Movements */}
      <Card>
        <CardHeader className="border-b border-[#ECEAE0]">
          <CardTitle className="text-base">Recent Stock Movements ({movements.length})</CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          {movements.length === 0 ? (
            <div className="py-8 text-center text-sm text-[#5E6862]">No stock movements yet.</div>
          ) : (
            <div className="max-h-72 overflow-y-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="bg-[#FAF9F5] font-semibold text-[#5E6862]">
                  <tr>
                    <th className="px-4 py-2.5">Product</th>
                    <th className="px-4 py-2.5">Type</th>
                    <th className="px-4 py-2.5 text-right">Change</th>
                    <th className="px-4 py-2.5 text-right">Resulting Stock</th>
                    <th className="px-4 py-2.5">Note / Ref</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#ECEAE0]">
                  {movements.slice(0, 25).map((m) => (
                    <tr key={m.id}>
                      <td className="px-4 py-2 font-medium text-[#173D32]">
                        {m.product_name} ({m.product_sku})
                      </td>
                      <td className="px-4 py-2">{m.movement_type}</td>
                      <td className="tabular-nums px-4 py-2 text-right font-semibold">
                        {m.delta_display} {m.product_unit}
                      </td>
                      <td className="tabular-nums px-4 py-2 text-right">
                        {m.resulting_stock_display} {m.product_unit}
                      </td>
                      <td className="px-4 py-2 text-[#5E6862]">
                        {m.note || m.reference_id || "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Add / Edit Product Dialog */}
      <Dialog open={prodDialogOpen} onOpenChange={setProdDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{editingProduct ? "Edit Product" : "Add New Product"}</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleSaveProduct} className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Product Name</label>
                <Input value={formName} onChange={(e) => setFormName(e.target.value)} required />
              </div>
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">SKU (optional)</label>
                <Input value={formSku} onChange={(e) => setFormSku(e.target.value)} placeholder="Auto-generated" />
              </div>
            </div>
            <div className="grid grid-cols-3 gap-3">
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Category</label>
                <Input value={formCategory} onChange={(e) => setFormCategory(e.target.value)} />
              </div>
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Unit</label>
                <select
                  value={formUnit}
                  onChange={(e) => setFormUnit(e.target.value)}
                  className="h-10 w-full rounded-lg border border-[#D5D1C3] bg-white px-2 text-sm"
                >
                  {UNITS.map((u) => (
                    <option key={u} value={u}>{u}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">GST %</label>
                <select
                  value={formGst}
                  onChange={(e) => setFormGst(Number(e.target.value))}
                  className="h-10 w-full rounded-lg border border-[#D5D1C3] bg-white px-2 text-sm"
                >
                  {GST_RATES.map((g) => (
                    <option key={g} value={g}>{g}%</option>
                  ))}
                </select>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Purchase Price (₹)</label>
                <Input type="number" step="0.01" min="0" value={formPurchase} onChange={(e) => setFormPurchase(e.target.value)} />
              </div>
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Selling Price (₹)</label>
                <Input type="number" step="0.01" min="0" value={formSelling} onChange={(e) => setFormSelling(e.target.value)} />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              {!editingProduct && (
                <div>
                  <label className="text-xs font-semibold text-[#5E6862]">Initial Stock</label>
                  <Input type="number" step="0.001" min="0" value={formInitialStock} onChange={(e) => setFormInitialStock(e.target.value)} />
                </div>
              )}
              <div>
                <label className="text-xs font-semibold text-[#5E6862]">Low-Stock Alert Threshold</label>
                <Input type="number" step="0.001" min="0" value={formThreshold} onChange={(e) => setFormThreshold(e.target.value)} />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setProdDialogOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={savingProd}>
                {savingProd ? "Saving..." : editingProduct ? "Save Changes" : "Add Product"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Stock Movement Dialog */}
      <Dialog open={stockDialogProd !== null} onOpenChange={(o) => !o && setStockDialogProd(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Update Stock — {stockDialogProd?.name}</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleSubmitStock} className="space-y-3">
            <div className="flex gap-2">
              {(["STOCK_IN", "STOCK_OUT", "ADJUSTMENT"] as const).map((mt) => (
                <button
                  key={mt}
                  type="button"
                  onClick={() => setMoveType(mt)}
                  className={`flex-1 rounded-lg border px-3 py-2 text-xs font-semibold cursor-pointer ${
                    moveType === mt
                      ? "border-[#173D32] bg-[#173D32] text-white"
                      : "border-[#D5D1C3] bg-white text-[#282E2B]"
                  }`}
                >
                  {mt === "STOCK_IN" ? (
                    <span className="inline-flex items-center gap-1"><ArrowUpCircle className="h-3.5 w-3.5" /> Stock IN</span>
                  ) : mt === "STOCK_OUT" ? (
                    <span className="inline-flex items-center gap-1"><ArrowDownCircle className="h-3.5 w-3.5" /> Stock OUT</span>
                  ) : (
                    "Set Exact Stock"
                  )}
                </button>
              ))}
            </div>
            <div>
              <label className="text-xs font-semibold text-[#5E6862]">
                {moveType === "ADJUSTMENT"
                  ? `New Exact Stock (${stockDialogProd?.unit})`
                  : `Quantity (${stockDialogProd?.unit})`}
              </label>
              <Input
                type="number"
                step="0.001"
                min={moveType === "ADJUSTMENT" ? "0" : "0.001"}
                value={moveQty}
                onChange={(e) => setMoveQty(e.target.value)}
                required
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-[#5E6862]">Note</label>
              <Input value={moveNote} onChange={(e) => setMoveNote(e.target.value)} placeholder="e.g., Restock or damage" />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setStockDialogProd(null)}>Cancel</Button>
              <Button type="submit" disabled={savingMove}>
                {savingMove ? "Updating..." : "Confirm Stock Update"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
