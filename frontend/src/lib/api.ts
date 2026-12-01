import type { UiLanguage } from "@/i18n";

export type LanguageOption = "Auto" | "Hindi" | "Bengali" | "English";
export type ReminderLanguage =
  | "English"
  | "Hindi"
  | "Bengali"
  | "Odia"
  | "Tamil"
  | "Telugu";
export type TransactionType =
  | "CREDIT_PURCHASE"
  | "PAYMENT"
  | "ADVANCE_DEPOSIT"
  | "ADVANCE_ADJUSTMENT"
  | "FRACTIONAL_PAYMENT"
  | "opening_balance"
  | "credit"
  | "payment";
export type AmountType = "EXACT" | "FRACTION";
export type FractionBase = "CURRENT_OUTSTANDING" | "ORIGINAL_CREDIT";
export type SttModeOption = "auto" | "codemix" | "transcribe";

export interface HealthResponse {
  status: string;
  sarvam_ready: boolean;
  gemini_ready: boolean;
  stt_model: string;
  live_stt_model?: string;
  live_audio_format?: string;
  extraction_model: string;
}

export type LiveServerEvent =
  | {
      type: "ready";
      model: string;
      sample_rate: number;
      language_hint: string;
      session_id: string;
      resumed?: boolean;
    }
  | { type: "interim"; text: string; language_code?: string | null }
  | { type: "final"; text: string; language_code?: string | null }
  | { type: "status"; status: string; attempt?: number; message: string }
  | { type: "stopped"; session_id: string }
  | { type: "pong" }
  | { type: "error"; code: string; recoverable: boolean; message: string };

export interface ShopSettings {
  shop_id?: string;
  shop_name: string;
  owner_name: string;
  location: string;
  default_language: LanguageOption;
  ui_language?: UiLanguage;
  gst_registered?: boolean;
  gstin?: string;
  state_name?: string;
  allow_negative_stock?: boolean;
}

export interface CustomerAlias {
  id: number;
  customer_id: number;
  alias_name: string;
  normalized_alias: string;
  created_at: string;
  source: string;
}

export type MatchConfidence = "HIGH" | "MEDIUM" | "LOW";
export type IdentityDecision = "auto" | "use_existing" | "create_new";

export interface IdentityCandidate {
  id: number;
  name: string;
  outstanding_paise?: number;
  advance_paise?: number;
}

export interface CustomerIdentityResolution {
  extracted_name: string;
  normalized_name: string;
  transliterated_name: string;
  confidence: MatchConfidence;
  status: string;
  reason: string;
  matched_customer: IdentityCandidate | null;
  candidates: IdentityCandidate[];
}

export interface ValidationIdentityMatch {
  row: number;
  extracted_name: string;
  entered_name: string;
  confidence: MatchConfidence;
  status: string;
  reason: string;
  needs_confirmation: boolean;
  suggested_customer: IdentityCandidate | null;
  candidates: IdentityCandidate[];
}

export interface DuplicateCustomerGroup {
  group_key: string;
  confidence: MatchConfidence;
  reason: string;
  customers: CustomerSummary[];
}

export interface CustomerSummary {
  id: number;
  name: string;
  created_at: string;
  aliases?: CustomerAlias[];
  outstanding_paise: number;
  advance_paise: number;
  credit_paise: number;
  opening_balance_paise: number;
  payment_paise: number;
  advance_used_paise?: number;
  balance_paise: number;
  transaction_count: number;
  outstanding_formatted: string;
  advance_formatted: string;
  advance_used_formatted: string;
  credit_formatted: string;
  opening_balance_formatted: string;
  payment_formatted: string;
  balance_formatted: string;
  has_both_balances: boolean;
  status: "due" | "advance" | "settled";
}

export interface TransactionRecord {
  id: number;
  customer_id: number;
  customer_name: string;
  type: TransactionType;
  type_label: string;
  amount_paise: number;
  amount_formatted: string;
  source_transcript: string;
  description: string;
  amount_type?: AmountType;
  numerator?: number | null;
  denominator?: number | null;
  fraction_base?: FractionBase | null;
  payment_allocated_paise?: number;
  payment_allocated_formatted?: string;
  advance_adjustment_paise?: number;
  advance_adjustment_formatted?: string;
  resulting_outstanding_paise?: number;
  resulting_outstanding_formatted?: string;
  resulting_advance_paise?: number;
  resulting_advance_formatted?: string;
  source_kind: "Voice" | "Manual";
  source_display: string;
  status: string;
  created_at: string;
  batch_id: string;
}

export interface NotificationItem {
  id: string;
  level: "warning" | "info" | "due";
  key?: string;
  params?: Record<string, string>;
  title: string;
  message: string;
}

export interface DashboardData {
  total_outstanding_paise: number;
  total_outstanding_formatted: string;
  total_advance_paise: number;
  total_advance_formatted: string;
  net_balance_paise: number;
  net_balance_formatted: string;
  credit_today_paise: number;
  credit_today_formatted: string;
  payment_today_paise: number;
  payment_today_formatted: string;
  transactions_today_count: number;
  total_customers: number;
  total_transactions: number;
  due_customers_count: number;
  top_outstanding_customers: CustomerSummary[];
  recent_transactions: TransactionRecord[];
  notifications: NotificationItem[];
}

export interface TranscribeResponse {
  transcript: string;
  language_code: string;
  language_label: string;
  language_probability: number | null;
  mode: string;
  request_id: string;
  cached: boolean;
  digest: string;
}

export interface ExtractedItem {
  customer_name: string | null;
  transaction_type: TransactionType | null;
  amount: number | null;
  amount_rupees?: number | null;
  amount_type: AmountType;
  numerator: number | null;
  denominator: number | null;
  fraction_base: FractionBase | null;
  description: string;
  source_segment: string;
  is_uncertain: boolean;
  uncertainty_reason: string;
  missing_fields: string[];
  identity_resolution?: CustomerIdentityResolution;
}

export interface ExtractResponse {
  batch_id: string;
  original_transcript: string;
  detected_language: string;
  global_uncertainty: string;
  transactions: ExtractedItem[];
}

export interface EditablePendingRow {
  local_id: string;
  include: boolean;
  customer_name: string;
  extracted_name: string;
  selected_customer_id: number | null;
  identity_decision: IdentityDecision;
  save_alias: boolean;
  identity_resolution?: CustomerIdentityResolution;
  type: TransactionType;
  amount_rupees: string;
  amount_type: AmountType;
  numerator: string;
  denominator: string;
  fraction_base: FractionBase;
  description: string;
  is_uncertain: boolean;
  reviewed_by_user: boolean;
  uncertainty_reason: string;
  source_transcript: string;
}

export interface TransactionPreview {
  row: number;
  customer_id?: number | null;
  customer_name: string;
  extracted_name?: string;
  match_confidence?: MatchConfidence;
  match_status?: string;
  transaction_type: TransactionType;
  display_action: string;
  description: string;
  amount_type: AmountType;
  numerator: number | null;
  denominator: number | null;
  fraction_base: FractionBase | null;
  base_amount_formatted: string | null;
  amount_paise: number;
  amount_formatted: string;
  prior_outstanding_formatted: string;
  prior_advance_formatted: string;
  advance_used_paise: number;
  advance_used_formatted: string;
  payment_allocated_paise: number;
  payment_allocated_formatted: string;
  advance_added_paise: number;
  advance_added_formatted: string;
  new_outstanding_formatted: string;
  new_advance_formatted: string;
}

export interface AdvanceWarning {
  row?: number;
  customer_name: string;
  prior_balance_paise: number;
  payment_paise: number;
  new_balance_paise: number;
  prior_balance_formatted: string;
  payment_formatted: string;
  new_balance_formatted: string;
  advance_formatted: string;
  payment_allocated_formatted?: string;
  advance_added_formatted?: string;
}

export interface DuplicateWarning {
  row: number;
  customer_name: string;
  type: TransactionType;
  amount_paise: number;
  amount_formatted: string;
  existing_created_at: string;
}

export interface ValidationReportResponse {
  is_ready_to_save: boolean;
  blocking_errors: string[];
  new_customers: string[];
  identity_matches?: ValidationIdentityMatch[];
  previews: TransactionPreview[];
  advance_warnings: AdvanceWarning[];
  duplicate_warnings: DuplicateWarning[];
}

export interface ConfirmSaveResponse {
  saved_count: number;
  batch_id: string;
  created_customers: string[];
  advance_warnings: AdvanceWarning[];
  saved_transactions: Array<{
    id: number;
    customer_id: number;
    customer_name: string;
    type: TransactionType;
    amount_formatted: string;
    resulting_balance_formatted: string;
  }>;
}

export interface CustomerDetailResponse {
  customer: CustomerSummary;
  transactions: TransactionRecord[];
}

export interface ReminderResponse {
  customer: CustomerSummary;
  language: ReminderLanguage;
  shop_name: string;
  reminder_text: string;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    const detail =
      body && typeof body === "object" && "detail" in body
        ? String((body as { detail: unknown }).detail)
        : `Request failed (${res.status})`;
    throw new Error(detail);
  }
  return body as T;
}

export const api = {
  health: () => requestJson<HealthResponse>("/api/health"),
  getSettings: () => requestJson<ShopSettings>("/api/settings"),
  updateSettings: (payload: ShopSettings) =>
    requestJson<ShopSettings>("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  dashboard: () => requestJson<DashboardData>("/api/dashboard"),
  transcribeAudio: (
    file: Blob,
    filename: string,
    languageHint: LanguageOption,
    mode: SttModeOption
  ) => {
    const formData = new FormData();
    formData.append("file", file, filename);
    formData.append("language_hint", languageHint);
    formData.append("mode", mode);
    return requestJson<TranscribeResponse>("/api/voice/transcribe", {
      method: "POST",
      body: formData,
    });
  },
  extractTransactions: (transcript: string) =>
    requestJson<ExtractResponse>("/api/voice/extract", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ transcript }),
    }),
  validateTransactions: (rows: EditablePendingRow[], sourceTranscript: string) =>
    requestJson<ValidationReportResponse>("/api/transactions/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_transcript: sourceTranscript,
        rows: rows.map((r) => ({
          include: r.include,
          customer_name: r.customer_name,
          extracted_name: r.extracted_name || r.customer_name,
          selected_customer_id: r.selected_customer_id,
          identity_decision: r.identity_decision,
          save_alias: r.save_alias,
          type: r.type,
          amount_rupees:
            r.amount_type === "FRACTION" || r.amount_rupees.trim() === ""
              ? null
              : Number(r.amount_rupees),
          amount_type: r.amount_type,
          numerator: r.numerator.trim() === "" ? null : Number(r.numerator),
          denominator: r.denominator.trim() === "" ? null : Number(r.denominator),
          fraction_base: r.amount_type === "FRACTION" ? r.fraction_base : null,
          description: r.description,
          is_uncertain: r.is_uncertain,
          reviewed_by_user: r.reviewed_by_user,
          uncertainty_reason: r.uncertainty_reason,
          source_transcript: r.source_transcript || sourceTranscript,
        })),
      }),
    }),
  confirmTransactions: (
    rows: EditablePendingRow[],
    sourceTranscript: string,
    batchId: string,
    allowDuplicate: boolean
  ) =>
    requestJson<ConfirmSaveResponse>("/api/transactions/confirm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_transcript: sourceTranscript,
        batch_id: batchId,
        allow_duplicate: allowDuplicate,
        rows: rows.map((r) => ({
          include: r.include,
          customer_name: r.customer_name,
          extracted_name: r.extracted_name || r.customer_name,
          selected_customer_id: r.selected_customer_id,
          identity_decision: r.identity_decision,
          save_alias: r.save_alias,
          type: r.type,
          amount_rupees:
            r.amount_type === "FRACTION" || r.amount_rupees.trim() === ""
              ? null
              : Number(r.amount_rupees),
          amount_type: r.amount_type,
          numerator: r.numerator.trim() === "" ? null : Number(r.numerator),
          denominator: r.denominator.trim() === "" ? null : Number(r.denominator),
          fraction_base: r.amount_type === "FRACTION" ? r.fraction_base : null,
          description: r.description,
          is_uncertain: r.is_uncertain,
          reviewed_by_user: r.reviewed_by_user,
          uncertainty_reason: r.uncertainty_reason,
          source_transcript: r.source_transcript || sourceTranscript,
        })),
      }),
    }),
  listCustomers: (q = "") =>
    requestJson<{ customers: CustomerSummary[] }>(
      `/api/customers?q=${encodeURIComponent(q)}`
    ),
  createCustomer: (name: string, forceCreate = false) =>
    requestJson<CustomerSummary>("/api/customers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, force_create: forceCreate }),
    }),
  getCustomerDetail: (customerId: number) =>
    requestJson<CustomerDetailResponse>(`/api/customers/${customerId}`),
  resolveCustomer: (name: string) =>
    requestJson<CustomerIdentityResolution>(
      `/api/customers/resolve?name=${encodeURIComponent(name)}`
    ),
  listCustomerAliases: (customerId: number) =>
    requestJson<{ aliases: CustomerAlias[] }>(
      `/api/customers/${customerId}/aliases`
    ),
  addCustomerAlias: (customerId: number, aliasName: string, reassign = false) =>
    requestJson<{ alias: CustomerAlias }>(
      `/api/customers/${customerId}/aliases`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ alias_name: aliasName, reassign }),
      }
    ),
  deleteCustomerAlias: (customerId: number, aliasId: number) =>
    requestJson<{ deleted: boolean; alias_id: number }>(
      `/api/customers/${customerId}/aliases/${aliasId}`,
      { method: "DELETE" }
    ),
  listDuplicateCustomers: () =>
    requestJson<{ duplicates: DuplicateCustomerGroup[] }>(
      "/api/customers/duplicates"
    ),
  mergeCustomers: (sourceCustomerId: number, targetCustomerId: number) =>
    requestJson<{
      target_customer_id: number;
      target_customer_name: string;
      merged_customer_id: number;
      merged_customer_name: string;
      moved_transactions: number;
      customer: CustomerSummary;
    }>("/api/customers/merge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_customer_id: sourceCustomerId,
        target_customer_id: targetCustomerId,
      }),
    }),
  listTransactions: (params: {
    customerId?: number | null;
    txType?: string;
    q?: string;
  }) => {
    const sp = new URLSearchParams();
    if (params.customerId) sp.set("customer_id", String(params.customerId));
    if (params.txType && params.txType !== "all") sp.set("tx_type", params.txType);
    if (params.q) sp.set("q", params.q);
    return requestJson<{ transactions: TransactionRecord[] }>(
      `/api/transactions?${sp.toString()}`
    );
  },
  getReminder: (customerId: number, language: ReminderLanguage) =>
    requestJson<ReminderResponse>(
      `/api/reminders?customer_id=${customerId}&language=${encodeURIComponent(language)}`
    ),

  // --- Module 1: Inventory ---
  inventoryDashboard: () =>
    requestJson<InventoryDashboardData>("/api/inventory/dashboard"),
  listProducts: (params: { q?: string; category?: string; stockFilter?: string } = {}) => {
    const sp = new URLSearchParams();
    if (params.q) sp.set("q", params.q);
    if (params.category && params.category !== "all") sp.set("category", params.category);
    if (params.stockFilter && params.stockFilter !== "all") sp.set("stock_filter", params.stockFilter);
    return requestJson<{ products: ProductItem[] }>(`/api/products?${sp.toString()}`);
  },
  createProduct: (payload: {
    name: string;
    sku?: string;
    category: string;
    unit: string;
    purchase_price_rupees: number | string;
    selling_price_rupees: number | string;
    initial_stock: number | string;
    low_stock_threshold: number | string;
    gst_percent: number;
  }) =>
    requestJson<ProductItem>("/api/products", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  updateProduct: (productId: number, payload: Record<string, unknown>) =>
    requestJson<ProductItem>(`/api/products/${productId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  deleteProduct: (productId: number) =>
    requestJson<{ deleted: boolean; archived: boolean }>(`/api/products/${productId}`, {
      method: "DELETE",
    }),
  recordStock: (
    productId: number,
    payload: { movement_type: "STOCK_IN" | "STOCK_OUT" | "ADJUSTMENT"; quantity: number | string; note: string }
  ) =>
    requestJson<{ product: ProductItem; movement_id: number }>(`/api/products/${productId}/stock`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  listMovements: (productId?: number) =>
    requestJson<{ movements: InventoryMovement[] }>(
      `/api/inventory/movements${productId ? `?product_id=${productId}` : ""}`
    ),

  // --- Module 2: Billing & GST ---
  listInvoices: (params: { q?: string; invoiceType?: string; paymentStatus?: string; dateFrom?: string; dateTo?: string } = {}) => {
    const sp = new URLSearchParams();
    if (params.q) sp.set("q", params.q);
    if (params.invoiceType && params.invoiceType !== "all") sp.set("invoice_type", params.invoiceType);
    if (params.paymentStatus && params.paymentStatus !== "all") sp.set("payment_status", params.paymentStatus);
    if (params.dateFrom) sp.set("date_from", params.dateFrom);
    if (params.dateTo) sp.set("date_to", params.dateTo);
    return requestJson<{ invoices: InvoiceRecord[] }>(`/api/invoices?${sp.toString()}`);
  },
  getInvoice: (invoiceId: number) =>
    requestJson<InvoiceRecord & { whatsapp_summary?: string }>(`/api/invoices/${invoiceId}`),
  createInvoice: (payload: Record<string, unknown>) =>
    requestJson<InvoiceRecord>("/api/invoices", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  updateInvoice: (invoiceId: number, payload: Record<string, unknown>) =>
    requestJson<InvoiceRecord>(`/api/invoices/${invoiceId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  confirmInvoice: (invoiceId: number) =>
    requestJson<InvoiceRecord>(`/api/invoices/${invoiceId}/confirm`, {
      method: "POST",
    }),

  // --- Module 3: Suppliers ---
  supplierDashboard: () =>
    requestJson<SupplierDashboardData>("/api/suppliers/dashboard"),
  listSuppliers: (q = "") =>
    requestJson<{ suppliers: SupplierSummary[] }>(`/api/suppliers?q=${encodeURIComponent(q)}`),
  createSupplier: (payload: Record<string, unknown>) =>
    requestJson<SupplierSummary>("/api/suppliers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  getSupplierDetail: (supplierId: number, dateFrom = "", dateTo = "") => {
    const sp = new URLSearchParams();
    if (dateFrom) sp.set("date_from", dateFrom);
    if (dateTo) sp.set("date_to", dateTo);
    return requestJson<{ supplier: SupplierSummary; transactions: SupplierTransaction[] }>(
      `/api/suppliers/${supplierId}?${sp.toString()}`
    );
  },
  recordSupplierTx: (payload: Record<string, unknown>) =>
    requestJson<SupplierTransaction>("/api/supplier-transactions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  // --- Module 4: Cashbook ---
  cashbookSummary: (dateFrom = "", dateTo = "") => {
    const sp = new URLSearchParams();
    if (dateFrom) sp.set("date_from", dateFrom);
    if (dateTo) sp.set("date_to", dateTo);
    return requestJson<CashbookSummary>(`/api/cashbook/summary?${sp.toString()}`);
  },
  listCashbookEntries: (params: { dateFrom?: string; dateTo?: string; paymentMethod?: string; entryType?: string } = {}) => {
    const sp = new URLSearchParams();
    if (params.dateFrom) sp.set("date_from", params.dateFrom);
    if (params.dateTo) sp.set("date_to", params.dateTo);
    if (params.paymentMethod && params.paymentMethod !== "all") sp.set("payment_method", params.paymentMethod);
    if (params.entryType && params.entryType !== "all") sp.set("entry_type", params.entryType);
    return requestJson<{ entries: CashbookEntry[] }>(`/api/cashbook/entries?${sp.toString()}`);
  },
  createCashbookEntry: (payload: Record<string, unknown>) =>
    requestJson<CashbookEntry>("/api/cashbook/entries", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  // --- Module 5: 6-Language WhatsApp Reminders ---
  getReminderPreview: (customerId: number, language: ReminderLanguage, dueDate = "", phone = "") => {
    const sp = new URLSearchParams({
      customer_id: String(customerId),
      language,
    });
    if (dueDate) sp.set("due_date", dueDate);
    if (phone) sp.set("phone", phone);
    return requestJson<ReminderPreviewResponse>(`/api/reminders/preview?${sp.toString()}`);
  },
  listReminderHistory: (customerId?: number) =>
    requestJson<{ history: ReminderHistoryItem[] }>(
      `/api/reminders/history${customerId ? `?customer_id=${customerId}` : ""}`
    ),
  logReminderAction: (payload: {
    customer_id: number;
    language: ReminderLanguage;
    message_text: string;
    status: "PREPARED" | "MARKED_REMINDED" | "SNOOZED";
    due_date?: string;
    snoozed_until?: string;
  }) =>
    requestJson<ReminderHistoryItem>("/api/reminders/log", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  // --- Module 6: Analytics ---
  getAnalytics: (preset = "30d", dateFrom = "", dateTo = "") => {
    const sp = new URLSearchParams({ preset });
    if (dateFrom) sp.set("date_from", dateFrom);
    if (dateTo) sp.set("date_to", dateTo);
    return requestJson<AnalyticsResponse>(`/api/analytics?${sp.toString()}`);
  },
};

export interface ProductItem {
  id: number;
  shop_id: string;
  name: string;
  sku: string;
  category: string;
  unit: string;
  purchase_price_paise: number;
  purchase_price_formatted: string;
  selling_price_paise: number;
  selling_price_formatted: string;
  stock_milli: number;
  stock_qty: number;
  stock_qty_display: string;
  low_stock_threshold_milli: number;
  low_stock_threshold_qty: number;
  gst_rate_bps: number;
  gst_percent: number;
  is_out_of_stock: boolean;
  is_low_stock: boolean;
  stock_status: "in_stock" | "low_stock" | "out_of_stock";
  purchase_value_paise: number;
  purchase_value_formatted: string;
  selling_value_paise: number;
  selling_value_formatted: string;
}

export interface InventoryDashboardData {
  total_products: number;
  total_quantity_display: string;
  total_quantity: number;
  purchase_value_paise: number;
  purchase_value_formatted: string;
  selling_value_paise: number;
  selling_value_formatted: string;
  low_stock_count: number;
  out_of_stock_count: number;
  low_stock_products: ProductItem[];
  out_of_stock_products: ProductItem[];
  categories: string[];
}

export interface InventoryMovement {
  id: number;
  product_id: number;
  product_name: string;
  product_sku: string;
  product_unit: string;
  movement_type: string;
  delta_display: string;
  resulting_stock_display: string;
  unit_cost_formatted: string;
  reference_id: string;
  note: string;
  created_at: string;
}

export interface InvoiceItemRecord {
  id: number;
  product_id: number | null;
  item_name: string;
  unit: string;
  quantity: number;
  quantity_display: string;
  unit_price_paise: number;
  unit_price_formatted: string;
  discount_paise: number;
  gst_percent: number;
  taxable_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  gst_amount_paise: number;
  line_total_paise: number;
  line_total_formatted: string;
}

export interface InvoiceRecord {
  id: number;
  invoice_number: string;
  invoice_type: "SALE" | "PURCHASE" | "EXPENSE";
  invoice_date: string;
  status: "DRAFT" | "CONFIRMED" | "CANCELLED";
  customer_id: number | null;
  supplier_id: number | null;
  party_name: string;
  party_phone: string;
  is_gst_invoice: boolean;
  supply_type: "INTRA_STATE" | "INTER_STATE";
  pricing_mode: "EXCLUSIVE" | "INCLUSIVE";
  subtotal_paise: number;
  discount_paise: number;
  taxable_paise: number;
  taxable_formatted: string;
  cgst_paise: number;
  cgst_formatted: string;
  sgst_paise: number;
  sgst_formatted: string;
  igst_paise: number;
  igst_formatted: string;
  gst_total_paise: number;
  gst_total_formatted: string;
  grand_total_paise: number;
  grand_total_formatted: string;
  paid_paise: number;
  paid_formatted: string;
  balance_due_paise: number;
  balance_due_formatted: string;
  payment_status: "PAID" | "PARTIAL" | "UNPAID";
  payment_method: "cash" | "upi" | "bank" | "credit" | "other";
  notes: string;
  items: InvoiceItemRecord[];
}

export interface SupplierSummary {
  id: number;
  name: string;
  phone: string;
  address: string;
  opening_payable_paise: number;
  payable_paise: number;
  payable_formatted: string;
  advance_paid_paise: number;
  advance_paid_formatted: string;
  preferred_language: string;
  notes: string;
  transaction_count: number;
  status: "payable" | "advance" | "settled";
  created_at: string;
}

export interface SupplierTransaction {
  id: number;
  supplier_id: number;
  supplier_name: string;
  type: "PURCHASE" | "PAYMENT" | "OPENING_BALANCE";
  amount_paise: number;
  amount_formatted: string;
  payment_method: string;
  description: string;
  resulting_payable_paise: number;
  resulting_payable_formatted: string;
  resulting_advance_paise: number;
  resulting_advance_formatted: string;
  created_at: string;
}

export interface SupplierDashboardData {
  total_suppliers: number;
  total_payables_paise: number;
  total_payables_formatted: string;
  total_advance_paid_paise: number;
  payments_today_paise: number;
  purchases_today_paise: number;
  pending_suppliers_count: number;
}

export interface CashbookEntry {
  id: number;
  entry_date: string;
  entry_type: "IN" | "OUT";
  payment_method: "cash" | "bank" | "upi" | "other";
  amount_paise: number;
  amount_formatted: string;
  description: string;
  customer_name: string;
  supplier_name: string;
  invoice_number: string;
  created_at: string;
}

export interface CashbookSummary {
  date_from: string;
  date_to: string;
  opening_cash_paise: number;
  cash_received_paise: number;
  cash_paid_paise: number;
  expected_closing_cash_paise: number;
  total_inflow_paise: number;
  total_outflow_paise: number;
  monthly_inflow_paise: number;
  monthly_outflow_paise: number;
}

export interface ReminderPreviewResponse {
  customer_id: number;
  customer_name: string;
  outstanding_paise: number;
  outstanding_formatted: string;
  advance_paise: number;
  advance_formatted: string;
  last_transaction_date: string;
  due_date: string;
  language: ReminderLanguage;
  reminder_text: string;
  whatsapp_url: string;
}

export interface ReminderHistoryItem {
  id: number;
  customer_id: number;
  customer_name: string;
  language: string;
  message_text: string;
  outstanding_paise: number;
  advance_paise: number;
  due_date: string;
  status: "PREPARED" | "MARKED_REMINDED" | "SNOOZED";
  snoozed_until: string;
  created_at: string;
}

export interface AnalyticsResponse {
  preset: string;
  date_from: string;
  date_to: string;
  kpis: {
    today_sales_paise: number;
    today_purchases_paise: number;
    today_expenses_paise: number;
    today_collections_paise: number;
    monthly_sales_paise: number;
    monthly_purchases_paise: number;
    monthly_expenses_paise: number;
    total_outstanding_dues_paise: number;
    total_supplier_payables_paise: number;
    total_advance_balances_paise: number;
  };
  profit: {
    has_sufficient_cost_data: boolean;
    sales_revenue_paise: number;
    cogs_paise: number;
    expenses_paise: number;
    gross_profit_paise: number;
    net_profit_paise: number;
  };
  charts: {
    daily_sales_trend: Array<{ date: string; sales_paise: number; purchases_paise: number }>;
    monthly_sales_trend: Array<{ month: string; sales_paise: number; purchases_paise: number }>;
    purchase_vs_sales: { sales_paise: number; purchases_paise: number };
    expense_breakdown: Array<{ category: string; amount_paise: number }>;
    customer_outstanding_balances: Array<{ name: string; amount_paise: number }>;
    supplier_payable_balances: Array<{ name: string; amount_paise: number }>;
    inventory_valuation: { purchase_value_paise: number; selling_value_paise: number };
    low_stock_distribution: { in_stock: number; low_stock: number; out_of_stock: number };
    cash_inflow_vs_outflow: Array<{ date: string; inflow_paise: number; outflow_paise: number }>;
  };
}
