import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  Check,
  CheckCircle2,
  Clock,
  Copy,
  MessageSquareText,
  Send,
  ShieldCheck,
} from "lucide-react";
import type { UiLanguage } from "@/i18n";
import {
  api,
  type CustomerSummary,
  type ReminderHistoryItem,
  type ReminderLanguage,
  type ReminderPreviewResponse,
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
import { Input } from "@/components/ui/input";

interface RemindersPageProps {
  customers: CustomerSummary[];
  uiLanguage: UiLanguage;
  initialCustomerId: number | null;
}

const UI_TO_REMINDER_LANG: Record<UiLanguage, ReminderLanguage> = {
  en: "English",
  hi: "Hindi",
  bn: "Bengali",
};

export function RemindersPage({
  customers,
  uiLanguage,
  initialCustomerId,
}: RemindersPageProps) {
  const { t } = useTranslation();
  const [customerId, setCustomerId] = useState<number | null>(
    initialCustomerId ?? customers[0]?.id ?? null
  );
  const [language, setLanguage] = useState<ReminderLanguage>(
    UI_TO_REMINDER_LANG[uiLanguage]
  );
  const [dueDate, setDueDate] = useState("");
  const [phone, setPhone] = useState("");
  const [preview, setPreview] = useState<ReminderPreviewResponse | null>(null);
  const [editedText, setEditedText] = useState("");
  const [history, setHistory] = useState<ReminderHistoryItem[]>([]);
  const [copied, setCopied] = useState(false);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  useEffect(() => {
    setLanguage(UI_TO_REMINDER_LANG[uiLanguage]);
  }, [uiLanguage]);

  useEffect(() => {
    if (initialCustomerId) {
      setCustomerId(initialCustomerId);
    } else if (!customerId && customers.length > 0) {
      setCustomerId(customers[0].id);
    }
  }, [initialCustomerId, customers, customerId]);

  const loadHistory = useCallback(async (cid: number | null) => {
    if (!cid) return;
    try {
      const res = await api.listReminderHistory(cid);
      setHistory(res.history);
    } catch {
      setHistory([]);
    }
  }, []);

  useEffect(() => {
    if (!customerId) {
      setPreview(null);
      setHistory([]);
      return;
    }
    let cancelled = false;
    api
      .getReminderPreview(customerId, language, dueDate, phone)
      .then((res) => {
        if (!cancelled) {
          setPreview(res);
          setEditedText(res.reminder_text);
        }
      })
      .catch(() => {
        if (!cancelled) setPreview(null);
      });
    loadHistory(customerId);
    return () => {
      cancelled = true;
    };
  }, [customerId, language, dueDate, phone, loadHistory]);

  async function handleCopy() {
    if (!editedText) return;
    await navigator.clipboard.writeText(editedText);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  }

  function handleOpenWhatsApp() {
    if (!editedText) return;
    const digits = phone.replace(/\D/g, "");
    const target = digits.length === 10 ? `91${digits}` : digits;
    const url = `https://wa.me/${target}?text=${encodeURIComponent(editedText)}`;
    window.open(url, "_blank", "noopener,noreferrer");
  }

  async function handleLogAction(status: "MARKED_REMINDED" | "SNOOZED") {
    if (!customerId || !editedText) return;
    setActionNotice(null);
    const snoozeDate =
      status === "SNOOZED"
        ? new Date(Date.now() + 3 * 86400000).toISOString().slice(0, 10)
        : "";
    await api.logReminderAction({
      customer_id: customerId,
      language,
      message_text: editedText,
      status,
      due_date: dueDate,
      snoozed_until: snoozeDate,
    });
    setActionNotice(
      status === "MARKED_REMINDED"
        ? "Logged as reminded in reminder history."
        : `Snoozed reminder until ${snoozeDate}.`
    );
    await loadHistory(customerId);
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1.25fr_0.9fr]">
        <Card>
          <CardHeader className="border-b border-[#ECEAE0]">
            <CardTitle className="flex items-center gap-2 text-lg">
              <MessageSquareText className="h-5 w-5 text-[#39785B]" />
              {t("reminders.title")}
            </CardTitle>
            <CardDescription>{t("reminders.subtitle")}</CardDescription>
          </CardHeader>

          <CardContent className="space-y-5 pt-5">
            {customers.length === 0 ? (
              <div className="py-8 text-center text-sm text-[#5E6862]">
                {t("reminders.empty")}
              </div>
            ) : (
              <>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <label
                      htmlFor="rem-cust"
                      className="text-xs font-semibold tracking-wide text-[#5E6862]"
                    >
                      {t("reminders.selectCustomer")}
                    </label>
                    <select
                      id="rem-cust"
                      value={customerId ?? ""}
                      onChange={(e) => setCustomerId(Number(e.target.value))}
                      className="h-10 w-full rounded-lg border border-[#D5D1C3] bg-white px-3 text-sm font-medium text-[#173D32] focus:border-[#39785B] focus:outline-none"
                    >
                      {customers.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name} — {t("customers.outLabel")}{" "}
                          {formatCurrencyPaise(c.outstanding_paise, uiLanguage)} |{" "}
                          {t("customers.advLabel")}{" "}
                          {formatCurrencyPaise(c.advance_paise, uiLanguage)}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="space-y-1.5">
                    <label
                      htmlFor="rem-lang"
                      className="text-xs font-semibold tracking-wide text-[#5E6862]"
                    >
                      {t("reminders.templateLanguage")}
                    </label>
                    <select
                      id="rem-lang"
                      value={language}
                      onChange={(e) =>
                        setLanguage(e.target.value as ReminderLanguage)
                      }
                      className="h-10 w-full rounded-lg border border-[#D5D1C3] bg-white px-3 text-sm font-medium text-[#173D32] focus:border-[#39785B] focus:outline-none"
                    >
                      <option value="English">English</option>
                      <option value="Hindi">हिंदी (Hindi)</option>
                      <option value="Bengali">বাংলা (Bengali)</option>
                      <option value="Odia">ଓଡ଼ିଆ (Odia)</option>
                      <option value="Tamil">தமிழ் (Tamil)</option>
                      <option value="Telugu">తెలుగు (Telugu)</option>
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <label className="text-xs font-semibold text-[#5E6862]">
                      Customer WhatsApp Phone (optional)
                    </label>
                    <Input
                      value={phone}
                      onChange={(e) => setPhone(e.target.value)}
                      placeholder="10-digit mobile number"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-xs font-semibold text-[#5E6862]">
                      Due Date (optional)
                    </label>
                    <Input
                      type="date"
                      value={dueDate}
                      onChange={(e) => setDueDate(e.target.value)}
                    />
                  </div>
                </div>

                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <label
                      htmlFor="rem-message"
                      className="text-xs font-semibold tracking-wide text-[#5E6862]"
                    >
                      {t("reminders.previewLabel")}
                    </label>
                    <div className="flex flex-wrap gap-2">
                      <Button
                        type="button"
                        variant={copied ? "default" : "outline"}
                        size="sm"
                        onClick={handleCopy}
                        disabled={!editedText}
                      >
                        {copied ? (
                          <>
                            <Check className="h-3.5 w-3.5" />
                            {t("reminders.copied")}
                          </>
                        ) : (
                          <>
                            <Copy className="h-3.5 w-3.5" />
                            {t("reminders.copyMessage")}
                          </>
                        )}
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        onClick={handleOpenWhatsApp}
                        disabled={!editedText}
                      >
                        <Send className="h-3.5 w-3.5" />
                        Open WhatsApp
                      </Button>
                    </div>
                  </div>
                  <textarea
                    id="rem-message"
                    value={editedText}
                    onChange={(e) => setEditedText(e.target.value)}
                    rows={5}
                    className="w-full rounded-lg border border-[#D5D1C3] bg-[#FAF9F5] p-3.5 text-sm leading-relaxed text-[#282E2B] focus:border-[#39785B] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#39785B]/25"
                  />
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                    <div className="flex gap-2">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => handleLogAction("MARKED_REMINDED")}
                        disabled={!editedText}
                      >
                        <CheckCircle2 className="h-3.5 w-3.5 text-[#39785B]" />
                        Mark as Reminded
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => handleLogAction("SNOOZED")}
                        disabled={!editedText}
                      >
                        <Clock className="h-3.5 w-3.5 text-[#D9A65A]" />
                        Snooze 3 Days
                      </Button>
                    </div>
                    {actionNotice && (
                      <span className="text-xs font-medium text-[#265A42]">{actionNotice}</span>
                    )}
                  </div>
                </div>
              </>
            )}
          </CardContent>
        </Card>

        {/* Right Summary Panel */}
        <Card className="h-fit">
          <CardHeader className="border-b border-[#ECEAE0]">
            <CardTitle className="text-base">{t("reminders.verifiedTitle")}</CardTitle>
            <CardDescription>{t("reminders.verifiedSub")}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 pt-5">
            {preview ? (
              <>
                <div className="grid grid-cols-2 gap-3">
                  <div className="rounded-xl border border-[#E2DFD2] bg-[#F6F5EF] p-4">
                    <div className="text-xs font-semibold tracking-wide text-[#5E6862]">
                      {t("terms.outstandingBalance")}
                    </div>
                    <div className="font-heading tabular-nums mt-1 text-2xl font-extrabold text-[#173D32]">
                      {formatCurrencyPaise(preview.outstanding_paise, uiLanguage)}
                    </div>
                  </div>
                  <div className="rounded-xl border border-[#39785B]/30 bg-[#F0F7F3] p-4">
                    <div className="text-xs font-semibold tracking-wide text-[#265A42]">
                      {t("terms.advanceBalance")}
                    </div>
                    <div className="font-heading tabular-nums mt-1 text-2xl font-extrabold text-[#265A42]">
                      {formatCurrencyPaise(preview.advance_paise, uiLanguage)}
                    </div>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge
                    variant={
                      preview.outstanding_paise > 0
                        ? "amber"
                        : preview.advance_paise > 0
                        ? "success"
                        : "neutral"
                    }
                  >
                    {preview.outstanding_paise > 0
                      ? t("reminders.paymentDueBadge")
                      : preview.advance_paise > 0
                      ? t("reminders.advanceWalletBadge")
                      : t("reminders.settledBadge")}
                  </Badge>
                  {preview.last_transaction_date && (
                    <span className="text-xs text-[#5E6862]">
                      Last Entry: {preview.last_transaction_date}
                    </span>
                  )}
                </div>

                <div className="flex items-start gap-2.5 rounded-lg border border-[#39785B]/25 bg-[#F0F7F3] p-3.5 text-xs text-[#173D32]">
                  <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-[#39785B]" />
                  <span>{t("reminders.pythonGuarantee")}</span>
                </div>
              </>
            ) : (
              <div className="py-8 text-center text-sm text-[#5E6862]">
                {t("reminders.selectPrompt")}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Reminder History */}
      <Card>
        <CardHeader className="border-b border-[#ECEAE0]">
          <CardTitle className="text-base">Reminder History ({history.length})</CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          {history.length === 0 ? (
            <div className="py-8 text-center text-sm text-[#5E6862]">
              No logged reminders for this customer yet.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#FAF9F5] font-semibold text-[#5E6862]">
                  <tr>
                    <th className="px-4 py-2.5">Time</th>
                    <th className="px-4 py-2.5">Language</th>
                    <th className="px-4 py-2.5">Status</th>
                    <th className="px-4 py-2.5 text-right">Outstanding</th>
                    <th className="px-4 py-2.5">Message</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#ECEAE0]">
                  {history.map((h) => (
                    <tr key={h.id}>
                      <td className="px-4 py-2.5 text-[#5E6862]">
                        {formatUtcTimestamp(h.created_at, uiLanguage)}
                      </td>
                      <td className="px-4 py-2.5 font-medium">{h.language}</td>
                      <td className="px-4 py-2.5">
                        <Badge variant={h.status === "MARKED_REMINDED" ? "success" : "amber"}>
                          {h.status}
                          {h.snoozed_until ? ` (${h.snoozed_until})` : ""}
                        </Badge>
                      </td>
                      <td className="tabular-nums px-4 py-2.5 text-right font-semibold">
                        {formatCurrencyPaise(h.outstanding_paise, uiLanguage)}
                      </td>
                      <td className="max-w-md truncate px-4 py-2.5 text-[#5E6862]">{h.message_text}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
