import React, { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  GitMerge,
  MessageSquareText,
  Plus,
  Search,
  Tag,
  UserPlus,
  X,
} from "lucide-react";
import type { UiLanguage } from "@/i18n";
import {
  api,
  type CustomerDetailResponse,
  type CustomerSummary,
  type DuplicateCustomerGroup,
} from "@/lib/api";
import {
  cn,
  formatCurrencyPaise,
  formatUtcTimestamp,
  localizeBackendMessage,
} from "@/lib/utils";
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
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

interface CustomersPageProps {
  customers: CustomerSummary[];
  uiLanguage: UiLanguage;
  selectedCustomerId: number | null;
  onSelectCustomer: (customerId: number) => void;
  onRefresh: () => void;
  onGenerateReminder: (customerId: number) => void;
}

export function CustomersPage({
  customers,
  uiLanguage,
  selectedCustomerId,
  onSelectCustomer,
  onRefresh,
  onGenerateReminder,
}: CustomersPageProps) {
  const { t } = useTranslation();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<
    "all" | "due" | "advance" | "settled"
  >("all");
  const [detail, setDetail] = useState<CustomerDetailResponse | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [addOpen, setAddOpen] = useState(false);
  const [newCustomerName, setNewCustomerName] = useState("");
  const [addError, setAddError] = useState<string | null>(null);
  const [isAdding, setIsAdding] = useState(false);

  // Alias & Duplicate resolution state
  const [aliasInput, setAliasInput] = useState("");
  const [aliasError, setAliasError] = useState<string | null>(null);
  const [isAddingAlias, setIsAddingAlias] = useState(false);
  const [duplicateGroups, setDuplicateGroups] = useState<
    DuplicateCustomerGroup[]
  >([]);
  const [dupDialogOpen, setDupDialogOpen] = useState(false);
  const [primaryByGroup, setPrimaryByGroup] = useState<Record<string, number>>(
    {}
  );
  const [isMerging, setIsMerging] = useState(false);
  const [mergeError, setMergeError] = useState<string | null>(null);
  const [mergeSuccessMsg, setMergeSuccessMsg] = useState<string | null>(null);

  const filtered = customers.filter((c) => {
    const q = search.trim().toLowerCase();
    const matchesSearch =
      !q ||
      c.name.toLowerCase().includes(q) ||
      Boolean(
        c.aliases?.some((a) => a.alias_name.toLowerCase().includes(q))
      );
    const matchesStatus = statusFilter === "all" || c.status === statusFilter;
    return matchesSearch && matchesStatus;
  });

  useEffect(() => {
    let cancelled = false;
    api
      .listDuplicateCustomers()
      .then((res) => {
        if (!cancelled) {
          setDuplicateGroups(res.duplicates);
          const initChoices: Record<string, number> = {};
          res.duplicates.forEach((g) => {
            if (g.customers.length > 0) {
              // Suggest keeping the account with more transactions (or Latin/earliest)
              const sorted = [...g.customers].sort(
                (a, b) =>
                  b.transaction_count - a.transaction_count || a.id - b.id
              );
              initChoices[g.group_key] = sorted[0].id;
            }
          });
          setPrimaryByGroup(initChoices);
        }
      })
      .catch(() => {
        if (!cancelled) setDuplicateGroups([]);
      });
    return () => {
      cancelled = true;
    };
  }, [customers]);

  const effectiveSelectedId =
    selectedCustomerId && customers.some((c) => c.id === selectedCustomerId)
      ? selectedCustomerId
      : filtered[0]?.id ?? customers[0]?.id ?? null;

  useEffect(() => {
    if (!effectiveSelectedId) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    api
      .getCustomerDetail(effectiveSelectedId)
      .then((res) => {
        if (!cancelled) setDetail(res);
      })
      .catch(() => {
        if (!cancelled) setDetail(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [effectiveSelectedId, customers]);

  async function handleAddCustomer(e: React.FormEvent) {
    e.preventDefault();
    setAddError(null);
    if (!newCustomerName.trim()) {
      setAddError(t("errors.missingCustomerName"));
      return;
    }
    setIsAdding(true);
    try {
      const created = await api.createCustomer(newCustomerName.trim());
      setNewCustomerName("");
      setAddOpen(false);
      onRefresh();
      onSelectCustomer(created.id);
    } catch (err) {
      const raw = err instanceof Error ? err.message : "";
      setAddError(
        raw ? localizeBackendMessage(raw, t) : t("errors.customerCreateFailed")
      );
    } finally {
      setIsAdding(false);
    }
  }

  async function refreshCurrentDetail(customerId: number) {
    try {
      const updated = await api.getCustomerDetail(customerId);
      setDetail(updated);
    } catch {
      // Ignore transient refresh failure
    }
  }

  async function handleAddAlias(e: React.FormEvent) {
    e.preventDefault();
    if (!detail || !aliasInput.trim()) return;
    setAliasError(null);
    setIsAddingAlias(true);
    try {
      await api.addCustomerAlias(detail.customer.id, aliasInput.trim());
      setAliasInput("");
      await refreshCurrentDetail(detail.customer.id);
      onRefresh();
    } catch (err) {
      const raw = err instanceof Error ? err.message : "";
      setAliasError(raw || t("errors.customerCreateFailed"));
    } finally {
      setIsAddingAlias(false);
    }
  }

  async function handleDeleteAlias(aliasId: number) {
    if (!detail) return;
    setAliasError(null);
    try {
      await api.deleteCustomerAlias(detail.customer.id, aliasId);
      await refreshCurrentDetail(detail.customer.id);
      onRefresh();
    } catch (err) {
      const raw = err instanceof Error ? err.message : "";
      setAliasError(raw || t("errors.saveFailed"));
    }
  }

  async function handleMergeAccount(sourceId: number, targetId: number) {
    setMergeError(null);
    setMergeSuccessMsg(null);
    setIsMerging(true);
    try {
      const res = await api.mergeCustomers(sourceId, targetId);
      setMergeSuccessMsg(
        t("customers.mergeSuccess", {
          source: res.merged_customer_name,
          target: res.target_customer_name,
          count: res.moved_transactions,
        })
      );
      onSelectCustomer(res.target_customer_id);
      onRefresh();
    } catch (err) {
      const raw = err instanceof Error ? err.message : "";
      setMergeError(raw || t("errors.saveFailed"));
    } finally {
      setIsMerging(false);
    }
  }

  const filterLabels: Record<"all" | "due" | "advance" | "settled", string> = {
    all: t("customers.filterAll"),
    due: t("customers.filterDue"),
    advance: t("customers.filterAdvance"),
    settled: t("customers.filterSettled"),
  };

  return (
    <div className="space-y-5">
      {/* Top Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative w-64 sm:w-72">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[#748079]" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("customers.searchPlaceholder")}
              className="pl-9"
            />
          </div>
          <div className="flex flex-wrap items-center gap-1 rounded-lg border border-[#D5D1C3] bg-white p-1">
            {(["all", "due", "advance", "settled"] as const).map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => setStatusFilter(st)}
                className={cn(
                  "rounded-md px-3 py-1 text-xs font-semibold transition-colors cursor-pointer",
                  statusFilter === st
                    ? "bg-[#173D32] text-white"
                    : "text-[#5E6862] hover:bg-[#F6F5EF]"
                )}
              >
                {filterLabels[st]}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {duplicateGroups.length > 0 && (
            <Dialog open={dupDialogOpen} onOpenChange={setDupDialogOpen}>
              <DialogTrigger asChild>
                <Button variant="outline" className="border-[#D9A65A] text-[#8A5A12] bg-[#FFFBEB] hover:bg-[#FEF3C7]">
                  <GitMerge className="h-4 w-4" />
                  {t("customers.duplicatesReviewBtn")} ({duplicateGroups.length})
                </Button>
              </DialogTrigger>
              <DialogContent className="max-w-2xl">
                <DialogHeader>
                  <DialogTitle>{t("customers.duplicatesTitle")}</DialogTitle>
                  <p className="text-xs text-[#5E6862]">
                    {t("customers.duplicatesDesc")}
                  </p>
                </DialogHeader>
                <div className="max-h-[440px] space-y-4 overflow-y-auto py-1">
                  {mergeError && (
                    <div className="rounded-lg border border-[#DC2626]/30 bg-[#FEF2F2] px-3 py-2 text-xs text-[#991B1B]">
                      {mergeError}
                    </div>
                  )}
                  {mergeSuccessMsg && (
                    <div className="rounded-lg border border-[#39785B]/35 bg-[#ECFDF5] px-3 py-2 text-xs text-[#173D32]">
                      {mergeSuccessMsg}
                    </div>
                  )}
                  {duplicateGroups.length === 0 ? (
                    <div className="py-6 text-center text-sm text-[#5E6862]">
                      {t("customers.duplicatesNone")}
                    </div>
                  ) : (
                    duplicateGroups.map((group) => {
                      const targetId =
                        primaryByGroup[group.group_key] ??
                        group.customers[0]?.id;
                      const secondaries = group.customers.filter(
                        (c) => c.id !== targetId
                      );
                      return (
                        <div
                          key={group.group_key}
                          className="space-y-3 rounded-xl border border-[#D8D4C5] bg-[#FAF9F5] p-4"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="text-xs text-[#5E6862]">
                              {group.reason}
                            </div>
                            <Badge
                              variant={
                                group.confidence === "HIGH" ? "amber" : "neutral"
                              }
                            >
                              {group.confidence}
                            </Badge>
                          </div>

                          <div className="space-y-2">
                            <div className="text-xs font-semibold text-[#173D32]">
                              {t("customers.keepPrimaryLabel")}
                            </div>
                            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                              {group.customers.map((cand) => {
                                const isTarget = cand.id === targetId;
                                return (
                                  <button
                                    key={cand.id}
                                    type="button"
                                    onClick={() =>
                                      setPrimaryByGroup((prev) => ({
                                        ...prev,
                                        [group.group_key]: cand.id,
                                      }))
                                    }
                                    className={cn(
                                      "rounded-lg border p-3 text-left transition-colors cursor-pointer",
                                      isTarget
                                        ? "border-[#173D32] bg-white ring-1 ring-[#173D32]"
                                        : "border-[#D5D1C3] bg-white/60 hover:bg-white"
                                    )}
                                  >
                                    <div className="flex items-center justify-between gap-2">
                                      <span className="font-semibold text-[#173D32]">
                                        {cand.name}
                                      </span>
                                      <span className="text-[11px] text-[#5E6862]">
                                        #{cand.id}
                                      </span>
                                    </div>
                                    <div className="mt-1 text-xs text-[#5E6862]">
                                      {t("customers.outLabel")}{" "}
                                      <strong>
                                        {formatCurrencyPaise(
                                          cand.outstanding_paise,
                                          uiLanguage
                                        )}
                                      </strong>{" "}
                                      • {t("customers.advLabel")}{" "}
                                      <strong className="text-[#265A42]">
                                        {formatCurrencyPaise(
                                          cand.advance_paise,
                                          uiLanguage
                                        )}
                                      </strong>
                                    </div>
                                    <div className="mt-0.5 text-[11px] text-[#6B746F]">
                                      {t("customers.transactionsCount", {
                                        count: cand.transaction_count,
                                      })}
                                    </div>
                                  </button>
                                );
                              })}
                            </div>
                          </div>

                          {targetId &&
                            secondaries.map((sec) => (
                              <div
                                key={sec.id}
                                className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E2DFD2] pt-2.5"
                              >
                                <span className="text-xs text-[#3B443F]">
                                  {t("customers.mergeFromLabel")}:{" "}
                                  <strong>{sec.name}</strong> →{" "}
                                  <strong>
                                    {
                                      group.customers.find(
                                        (c) => c.id === targetId
                                      )?.name
                                    }
                                  </strong>
                                </span>
                                <Button
                                  type="button"
                                  size="sm"
                                  disabled={isMerging}
                                  onClick={() =>
                                    handleMergeAccount(sec.id, targetId)
                                  }
                                >
                                  <GitMerge className="h-3.5 w-3.5" />
                                  {isMerging
                                    ? t("customers.merging")
                                    : t("customers.mergeConfirmBtn")}
                                </Button>
                              </div>
                            ))}
                        </div>
                      );
                    })
                  )}
                </div>
              </DialogContent>
            </Dialog>
          )}

          <Dialog open={addOpen} onOpenChange={setAddOpen}>
          <DialogTrigger asChild>
            <Button>
              <UserPlus className="h-4 w-4" />
              {t("customers.addCustomer")}
            </Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("customers.addDialogTitle")}</DialogTitle>
            </DialogHeader>
            <form onSubmit={handleAddCustomer} className="space-y-4">
              <div className="space-y-1.5">
                <label
                  htmlFor="new-customer-input"
                  className="text-xs font-semibold tracking-wide text-[#5E6862]"
                >
                  {t("customers.fullNameLabel")}
                </label>
                <Input
                  id="new-customer-input"
                  value={newCustomerName}
                  onChange={(e) => setNewCustomerName(e.target.value)}
                  placeholder={t("customers.fullNamePlaceholder")}
                  autoFocus
                />
              </div>
              {addError && (
                <div className="rounded-lg border border-[#DC2626]/30 bg-[#FEF2F2] px-3 py-2 text-xs text-[#991B1B]">
                  {addError}
                </div>
              )}
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setAddOpen(false)}
                >
                  {t("customers.cancel")}
                </Button>
                <Button type="submit" disabled={isAdding}>
                  <Plus className="h-4 w-4" />
                  {isAdding ? t("customers.saving") : t("customers.createAccount")}
                </Button>
              </div>
            </form>
          </DialogContent>
        </Dialog>
        </div>
      </div>

      {duplicateGroups.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#D9A65A] bg-[#FFFBEB] px-4 py-3 text-sm text-[#8A5A12]">
          <div className="flex items-center gap-2.5">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span className="font-medium">
              {t("customers.duplicatesBanner", {
                count: duplicateGroups.length,
              })}
            </span>
          </div>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => setDupDialogOpen(true)}
            className="border-[#D9A65A] bg-white text-[#8A5A12] hover:bg-[#FEF3C7]"
          >
            <GitMerge className="h-3.5 w-3.5" />
            {t("customers.duplicatesReviewBtn")}
          </Button>
        </div>
      )}

      {/* Master-Detail Split Layout */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[370px_1fr]">
        {/* Left: Customer List */}
        <Card className="h-fit">
          <CardHeader className="border-b border-[#ECEAE0]">
            <CardTitle className="text-base">
              {t("customers.partyAccounts", { count: filtered.length })}
            </CardTitle>
            <CardDescription>{t("customers.clickCustomer")}</CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            {filtered.length === 0 ? (
              <div className="px-4 py-8 text-center text-sm text-[#5E6862]">
                {t("customers.noMatch")}
              </div>
            ) : (
              <div className="max-h-[600px] divide-y divide-[#ECEAE0] overflow-y-auto">
                {filtered.map((c) => {
                  const selected = c.id === effectiveSelectedId;
                  return (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => onSelectCustomer(c.id)}
                      className={cn(
                        "flex w-full items-center justify-between gap-3 px-4 py-3.5 text-left transition-colors cursor-pointer",
                        selected
                          ? "bg-[#173D32]/8 border-l-4 border-l-[#173D32]"
                          : "hover:bg-[#FAF9F5]"
                      )}
                    >
                      <div className="min-w-0">
                        <div className="truncate font-semibold text-[#173D32]">
                          {c.name}
                        </div>
                        {c.aliases && c.aliases.length > 0 && (
                          <div className="truncate text-[11px] text-[#39785B]">
                            {c.aliases.map((a) => a.alias_name).join(", ")}
                          </div>
                        )}
                        <div className="text-xs text-[#5E6862]">
                          {t("customers.transactionsCount", {
                            count: c.transaction_count,
                          })}
                        </div>
                      </div>
                      <div className="text-right">
                        <div
                          className={cn(
                            "tabular-nums text-sm font-bold",
                            c.outstanding_paise > 0
                              ? "text-[#9C681B]"
                              : c.advance_paise > 0
                              ? "text-[#265A42]"
                              : "text-[#5E6862]"
                          )}
                        >
                          {c.outstanding_paise > 0
                            ? formatCurrencyPaise(c.outstanding_paise, uiLanguage)
                            : c.advance_paise > 0
                            ? formatCurrencyPaise(c.advance_paise, uiLanguage)
                            : formatCurrencyPaise(0, uiLanguage)}
                        </div>
                        <div className="mt-0.5 flex flex-wrap justify-end gap-1">
                          {c.outstanding_paise > 0 && (
                            <Badge variant="amber" className="text-[11px]">
                              {t("customers.statusDue")}
                            </Badge>
                          )}
                          {c.advance_paise > 0 && (
                            <Badge variant="success" className="text-[11px]">
                              {t("customers.statusAdvance")}{" "}
                              {formatCurrencyPaise(c.advance_paise, uiLanguage)}
                            </Badge>
                          )}
                          {c.outstanding_paise === 0 &&
                            c.advance_paise === 0 && (
                              <Badge variant="neutral" className="text-[11px]">
                                {t("customers.statusSettled")}
                              </Badge>
                            )}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Right: Customer-Specific Ledger */}
        <Card>
          {!detail ? (
            <CardContent className="py-16 text-center text-sm text-[#5E6862]">
              {loadingDetail
                ? t("customers.loadingLedger")
                : t("customers.selectOrAdd")}
            </CardContent>
          ) : (
            <>
              <CardHeader className="border-b border-[#ECEAE0] bg-[#FAF9F5] rounded-t-xl">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <CardTitle className="text-xl">
                      {detail.customer.name}
                    </CardTitle>
                    <CardDescription>
                      {t("customers.accountOpened", {
                        date: formatUtcTimestamp(
                          detail.customer.created_at,
                          uiLanguage
                        ),
                      })}
                    </CardDescription>
                  </div>
                  <Button
                    variant="outline"
                    onClick={() => onGenerateReminder(detail.customer.id)}
                  >
                    <MessageSquareText className="h-4 w-4 text-[#39785B]" />
                    {t("customers.generateReminder")}
                  </Button>
                </div>
              </CardHeader>

              <CardContent className="space-y-5 pt-5">
                {detail.customer.advance_paise > 0 && (
                  <div className="flex items-start gap-2.5 rounded-lg border border-[#39785B]/35 bg-[#F0F7F3] px-4 py-3 text-sm text-[#173D32]">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#39785B]" />
                    <span>
                      {t("customers.advanceNotice", {
                        name: detail.customer.name,
                        advance: formatCurrencyPaise(
                          detail.customer.advance_paise,
                          uiLanguage
                        ),
                      })}
                      {detail.customer.outstanding_paise > 0 && (
                        <>
                          {" "}
                          {t("customers.currentDueInline", {
                            amount: formatCurrencyPaise(
                              detail.customer.outstanding_paise,
                              uiLanguage
                            ),
                          })}
                        </>
                      )}
                    </span>
                  </div>
                )}

                {/* Prominent Dual Balance Cards */}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="rounded-xl border-2 border-[#D9A65A]/60 bg-[#FFFDF8] p-4">
                    <div className="text-xs font-semibold tracking-wide text-[#8A5A12]">
                      {t("terms.outstandingBalance")}
                    </div>
                    <div className="font-heading tabular-nums mt-1 text-2xl font-extrabold text-[#173D32]">
                      {formatCurrencyPaise(
                        detail.customer.outstanding_paise,
                        uiLanguage
                      )}
                    </div>
                    <div className="mt-1 text-xs text-[#6B746F]">
                      {t("customers.outstandingSub")}
                    </div>
                  </div>
                  <div className="rounded-xl border-2 border-[#39785B]/50 bg-[#F0F7F3] p-4">
                    <div className="text-xs font-semibold tracking-wide text-[#265A42]">
                      {t("terms.advanceBalance")}
                    </div>
                    <div className="font-heading tabular-nums mt-1 text-2xl font-extrabold text-[#265A42]">
                      {formatCurrencyPaise(
                        detail.customer.advance_paise,
                        uiLanguage
                      )}
                    </div>
                    <div className="mt-1 text-xs text-[#39785B]">
                      {t("customers.advanceSub")}
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                  <div className="rounded-lg border border-[#E2DFD2] bg-[#FAF9F5] p-3">
                    <div className="text-xs font-semibold text-[#5E6862]">
                      {t("terms.totalCreditPurchases")}
                    </div>
                    <div className="font-heading tabular-nums mt-1 text-lg font-bold text-[#173D32]">
                      {formatCurrencyPaise(
                        detail.customer.credit_paise,
                        uiLanguage
                      )}
                    </div>
                  </div>
                  <div className="rounded-lg border border-[#E2DFD2] bg-[#FAF9F5] p-3">
                    <div className="text-xs font-semibold text-[#5E6862]">
                      {t("terms.totalPayments")}
                    </div>
                    <div className="font-heading tabular-nums mt-1 text-lg font-bold text-[#265A42]">
                      {formatCurrencyPaise(
                        detail.customer.payment_paise,
                        uiLanguage
                      )}
                    </div>
                  </div>
                  <div className="rounded-lg border border-[#E2DFD2] bg-[#FAF9F5] p-3 col-span-2 sm:col-span-1">
                    <div className="text-xs font-semibold text-[#5E6862]">
                      {t("terms.openingDebt")}
                    </div>
                    <div className="font-heading tabular-nums mt-1 text-lg font-bold text-[#173D32]">
                      {formatCurrencyPaise(
                        detail.customer.opening_balance_paise,
                        uiLanguage
                      )}
                    </div>
                  </div>
                </div>

                {/* Confirmed Aliases & Alternative Script Names */}
                <div className="rounded-xl border border-[#E2DFD2] bg-[#FAF9F5] p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h4 className="font-heading flex items-center gap-1.5 text-sm font-bold text-[#173D32]">
                        <Tag className="h-4 w-4 text-[#39785B]" />
                        {t("customers.aliasesTitle", {
                          count: detail.customer.aliases?.length ?? 0,
                        })}
                      </h4>
                      <p className="text-xs text-[#5E6862]">
                        {t("customers.aliasesDesc")}
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-2">
                    {!detail.customer.aliases ||
                    detail.customer.aliases.length === 0 ? (
                      <span className="text-xs text-[#6B746F]">
                        {t("customers.noAliases")}
                      </span>
                    ) : (
                      detail.customer.aliases.map((alias) => (
                        <span
                          key={alias.id}
                          className="inline-flex items-center gap-1.5 rounded-full border border-[#39785B]/30 bg-white px-3 py-1 text-xs font-medium text-[#173D32]"
                        >
                          <span>{alias.alias_name}</span>
                          <button
                            type="button"
                            onClick={() => handleDeleteAlias(alias.id)}
                            aria-label={`${t("customers.removeAliasConfirm")} ${alias.alias_name}`}
                            className="rounded-full p-0.5 text-[#7A847E] hover:bg-[#FEF2F2] hover:text-[#B91C1C] cursor-pointer"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </span>
                      ))
                    )}
                  </div>

                  <form
                    onSubmit={handleAddAlias}
                    className="flex flex-wrap items-center gap-2"
                  >
                    <Input
                      value={aliasInput}
                      onChange={(e) => {
                        setAliasInput(e.target.value);
                        setAliasError(null);
                      }}
                      placeholder={t("customers.aliasPlaceholder")}
                      className="max-w-xs bg-white"
                    />
                    <Button
                      type="submit"
                      size="sm"
                      variant="outline"
                      disabled={isAddingAlias || !aliasInput.trim()}
                    >
                      <Plus className="h-3.5 w-3.5" />
                      {t("customers.addAlias")}
                    </Button>
                  </form>
                  {aliasError && (
                    <div className="rounded-lg border border-[#DC2626]/30 bg-[#FEF2F2] px-3 py-2 text-xs text-[#991B1B]">
                      {aliasError}
                    </div>
                  )}
                </div>

                <div>
                  <h4 className="font-heading mb-2.5 text-sm font-bold text-[#173D32]">
                    {t("customers.historyTitle", {
                      count: detail.transactions.length,
                    })}
                  </h4>
                  {detail.transactions.length === 0 ? (
                    <div className="rounded-lg border border-dashed border-[#D5D1C3] px-4 py-8 text-center text-sm text-[#5E6862]">
                      {t("customers.noCustomerTx")}
                    </div>
                  ) : (
                    <div className="overflow-x-auto rounded-lg border border-[#E2DFD2]">
                      <table className="w-full border-collapse text-left text-sm">
                        <thead className="bg-[#FAF9F5] text-xs font-semibold text-[#5E6862]">
                          <tr>
                            <th className="px-4 py-2.5">{t("customers.colDate")}</th>
                            <th className="px-4 py-2.5">{t("customers.colType")}</th>
                            <th className="px-4 py-2.5 text-right">
                              {t("customers.colAmount")}
                            </th>
                            <th className="px-4 py-2.5">
                              {t("customers.colAllocation")}
                            </th>
                            <th className="px-4 py-2.5">
                              {t("customers.colDescSource")}
                            </th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[#ECEAE0]">
                          {detail.transactions.map((tx) => (
                            <tr key={tx.id} className="hover:bg-[#FAF9F5]">
                              <td className="whitespace-nowrap px-4 py-2.5 text-xs text-[#5E6862]">
                                {formatUtcTimestamp(tx.created_at, uiLanguage)}
                              </td>
                              <td className="px-4 py-2.5">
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
                                  {t(`txTypes.${tx.type}`)}
                                  {tx.amount_type === "FRACTION" &&
                                  tx.numerator &&
                                  tx.denominator
                                    ? ` (${tx.numerator}/${tx.denominator})`
                                    : ""}
                                </Badge>
                              </td>
                              <td className="tabular-nums whitespace-nowrap px-4 py-2.5 text-right font-semibold text-[#282E2B]">
                                {formatCurrencyPaise(tx.amount_paise, uiLanguage)}
                              </td>
                              <td className="whitespace-nowrap px-4 py-2.5 text-xs text-[#4E5752]">
                                <div>
                                  {t("customers.outLabel")}{" "}
                                  <strong>
                                    {formatCurrencyPaise(
                                      tx.resulting_outstanding_paise ?? 0,
                                      uiLanguage
                                    )}
                                  </strong>
                                </div>
                                <div className="text-[#265A42]">
                                  {t("customers.advLabel")}{" "}
                                  <strong>
                                    {formatCurrencyPaise(
                                      tx.resulting_advance_paise ?? 0,
                                      uiLanguage
                                    )}
                                  </strong>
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
                              <td className="px-4 py-2.5 text-xs text-[#5E6862]">
                                {tx.description && (
                                  <div className="font-medium text-[#282E2B]">
                                    {tx.description}
                                  </div>
                                )}
                                <div className="max-w-[240px] truncate">
                                  {tx.source_transcript
                                    ? tx.source_transcript
                                    : t("transactions.sourceManual")}
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </CardContent>
            </>
          )}
        </Card>
      </div>
    </div>
  );
}
