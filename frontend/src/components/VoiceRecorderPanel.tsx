import React, { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  Mic,
  Plus,
  Radio,
  Sparkles,
  Square,
  Trash2,
  Upload,
  WifiOff,
} from "lucide-react";
import type { UiLanguage } from "@/i18n";
import {
  api,
  type AdvanceWarning,
  type AmountType,
  type ConfirmSaveResponse,
  type CustomerSummary,
  type EditablePendingRow,
  type FractionBase,
  type LanguageOption,
  type LiveServerEvent,
  type SttModeOption,
  type TransactionType,
  type ValidationReportResponse,
} from "@/lib/api";
import {
  buildLiveWebSocketUrl,
  startPcmMicCapture,
  type PcmMicHandle,
} from "@/lib/pcmStreamer";
import {
  cn,
  formatCurrencyPaise,
  formatDuration,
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
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

type VoiceEngineMode = "live" | "recorded";
type LiveStatus =
  | "idle"
  | "connecting"
  | "streaming"
  | "reconnecting"
  | "finalizing"
  | "interrupted";

interface VoiceRecorderPanelProps {
  uiLanguage: UiLanguage;
  voiceLanguage: LanguageOption;
  onVoiceLanguageChange: (lang: LanguageOption) => void;
  sarvamReady: boolean;
  geminiReady: boolean;
  compact?: boolean;
  onTransactionsSaved: () => void;
}

const WAVEFORM_BARS = 28;

export function VoiceRecorderPanel({
  uiLanguage,
  voiceLanguage,
  onVoiceLanguageChange,
  sarvamReady,
  geminiReady,
  compact = false,
  onTransactionsSaved,
}: VoiceRecorderPanelProps) {
  const { t } = useTranslation();
  const [engineMode, setEngineMode] = useState<VoiceEngineMode>("live");
  const [sttMode, setSttMode] = useState<SttModeOption>("auto");

  // Shared audio visualization & timer state
  const [isRecording, setIsRecording] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [waveform, setWaveform] = useState<number[]>(() =>
    Array.from({ length: WAVEFORM_BARS }, () => 14)
  );

  // Live Gemini 3.5 Transcribe Live WebSocket state
  const [liveStatus, setLiveStatus] = useState<LiveStatus>("idle");
  const [liveHintKey, setLiveHintKey] = useState<string>(
    "voice.liveHintDefault"
  );
  const [interimTranscript, setInterimTranscript] = useState("");
  const [finalSegments, setFinalSegments] = useState<string[]>([]);

  // Recorded Clip (Sarvam Saaras v4) state
  const [recordedBlob, setRecordedBlob] = useState<Blob | null>(null);
  const [recordedFilename, setRecordedFilename] = useState("recording.webm");
  const [audioPreviewUrl, setAudioPreviewUrl] = useState<string | null>(null);
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [detectedLanguageLabel, setDetectedLanguageLabel] = useState("");
  const [confidence, setConfidence] = useState<number | null>(null);
  const [sttModeUsed, setSttModeUsed] = useState("");
  const [duplicateSkipped, setDuplicateSkipped] = useState(false);

  // Shared Transcript -> Gemini Flash Lite Extraction -> Confirmation Table state
  const [transcript, setTranscript] = useState("");
  const [isExtracting, setIsExtracting] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [batchId, setBatchId] = useState("");
  const [globalUncertainty, setGlobalUncertainty] = useState("");
  const [pendingRows, setPendingRows] = useState<EditablePendingRow[]>([]);
  const [validation, setValidation] = useState<ValidationReportResponse | null>(
    null
  );
  const [allowDuplicate, setAllowDuplicate] = useState(false);
  const [committedBatchIds, setCommittedBatchIds] = useState<Set<string>>(
    () => new Set()
  );
  const [knownCustomers, setKnownCustomers] = useState<CustomerSummary[]>([]);
  const [matchDialogIdx, setMatchDialogIdx] = useState<number | null>(null);

  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<ConfirmSaveResponse | null>(
    null
  );

  // Media / WebSocket refs
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const animFrameRef = useRef<number | null>(null);
  const timerRef = useRef<number | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const pcmHandleRef = useRef<PcmMicHandle | null>(null);
  const liveLockRef = useRef(false);
  const liveStoppingRef = useRef(false);
  const finalSegmentsRef = useRef<string[]>([]);
  const interimRef = useRef<string>("");
  const lastExtractedTranscriptRef = useRef<string>("");

  useEffect(() => {
    api
      .listCustomers()
      .then((res) => setKnownCustomers(res.customers))
      .catch(() => undefined);
    return () => {
      closeLiveSessionCleanup();
      stopMediaCleanup();
      if (audioPreviewUrl) URL.revokeObjectURL(audioPreviewUrl);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Re-validate pending rows whenever user edits table
  useEffect(() => {
    if (pendingRows.length === 0) {
      setValidation(null);
      return;
    }
    const timer = window.setTimeout(async () => {
      try {
        const rep = await api.validateTransactions(pendingRows, transcript);
        setValidation(rep);
      } catch {
        // Keep last validation state on transient errors
      }
    }, 150);
    return () => window.clearTimeout(timer);
  }, [pendingRows, transcript]);

  function stopMediaCleanup() {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (animFrameRef.current !== null) {
      window.cancelAnimationFrame(animFrameRef.current);
      animFrameRef.current = null;
    }
    if (pcmHandleRef.current) {
      pcmHandleRef.current.stop();
      pcmHandleRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((tr) => tr.stop());
      streamRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => undefined);
      audioCtxRef.current = null;
    }
    setWaveform(Array.from({ length: WAVEFORM_BARS }, () => 14));
  }

  function closeLiveSessionCleanup() {
    if (wsRef.current) {
      try {
        if (
          wsRef.current.readyState === WebSocket.OPEN ||
          wsRef.current.readyState === WebSocket.CONNECTING
        ) {
          wsRef.current.close();
        }
      } catch {
        // Ignore close errors
      }
      wsRef.current = null;
    }
    liveLockRef.current = false;
    liveStoppingRef.current = false;
  }

  function startWaveformAndTimer(stream: MediaStream): AudioContext {
    const ctx = new window.AudioContext();
    audioCtxRef.current = ctx;
    const source = ctx.createMediaStreamSource(stream);
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 64;
    source.connect(analyser);
    const dataArray = new Uint8Array(analyser.frequencyBinCount);

    const tickWaveform = () => {
      analyser.getByteFrequencyData(dataArray);
      const bars = Array.from({ length: WAVEFORM_BARS }, (_, i) => {
        const val = dataArray[i % dataArray.length] ?? 0;
        return Math.max(12, Math.min(100, Math.round((val / 255) * 100)));
      });
      setWaveform(bars);
      animFrameRef.current = window.requestAnimationFrame(tickWaveform);
    };
    tickWaveform();

    setElapsedSeconds(0);
    timerRef.current = window.setInterval(() => {
      setElapsedSeconds((prev) => prev + 1);
    }, 1000);
    return ctx;
  }

  // -------------------------------------------------------------------------
  // Mode A: Gemini 3.5 Transcribe Live (WebSocket PCM streaming)
  // -------------------------------------------------------------------------
  async function startLiveStreaming() {
    if (liveLockRef.current || isRecording) return;
    if (!geminiReady) {
      setErrorMsg(t("errors.missingGeminiLive"));
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      setErrorMsg(t("errors.micUnavailable"));
      return;
    }

    liveLockRef.current = true;
    liveStoppingRef.current = false;
    setErrorMsg(null);
    setSaveSuccess(null);
    setLiveStatus("connecting");
    setLiveHintKey("voice.liveHintConnecting");
    setInterimTranscript("");
    setFinalSegments([]);
    finalSegmentsRef.current = [];
    interimRef.current = "";
    setDetectedLanguageLabel("");
    setConfidence(null);
    setSttModeUsed("");
    setDuplicateSkipped(false);
    setPendingRows([]);
    setGlobalUncertainty("");
    setValidation(null);
    lastExtractedTranscriptRef.current = "";

    const sessionId = crypto.randomUUID().replaceAll("-", "");
    const wsUrl = buildLiveWebSocketUrl(voiceLanguage, sessionId);

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      streamRef.current = stream;
      const ctx = startWaveformAndTimer(stream);

      const ws = new WebSocket(wsUrl);
      ws.binaryType = "arraybuffer";
      wsRef.current = ws;

      ws.onmessage = async (event: MessageEvent<string>) => {
        let payload: LiveServerEvent;
        try {
          payload = JSON.parse(event.data) as LiveServerEvent;
        } catch {
          return;
        }

        if (payload.type === "ready") {
          setLiveStatus("streaming");
          setLiveHintKey(
            payload.resumed ? "voice.liveHintResumed" : "voice.liveHintListening"
          );
          if (!pcmHandleRef.current && streamRef.current && audioCtxRef.current) {
            pcmHandleRef.current = await startPcmMicCapture(
              streamRef.current,
              ctx,
              (pcmBuffer) => {
                if (
                  wsRef.current &&
                  wsRef.current.readyState === WebSocket.OPEN &&
                  !liveStoppingRef.current
                ) {
                  wsRef.current.send(pcmBuffer);
                }
              }
            );
          }
          setIsRecording(true);
          return;
        }

        if (payload.type === "interim") {
          interimRef.current = payload.text;
          setInterimTranscript(payload.text);
          const combined = [...finalSegmentsRef.current, payload.text]
            .filter(Boolean)
            .join(" ")
            .trim();
          if (combined) setTranscript(combined);
          return;
        }

        if (payload.type === "final") {
          const committed = payload.text.trim();
          if (committed) {
            const next = [...finalSegmentsRef.current, committed];
            finalSegmentsRef.current = next;
            setFinalSegments(next);
            setTranscript(next.join(" ").trim());
          }
          interimRef.current = "";
          setInterimTranscript("");
          return;
        }

        if (payload.type === "status") {
          setLiveStatus(
            payload.status === "reconnecting" ? "reconnecting" : "streaming"
          );
          setLiveHintKey("voice.liveHintReconnecting");
          return;
        }

        if (payload.type === "stopped") {
          if (
            finalSegmentsRef.current.length === 0 &&
            interimRef.current.trim()
          ) {
            setTranscript(interimRef.current.trim());
          }
          setInterimTranscript("");
          setLiveStatus("idle");
          setLiveHintKey("voice.liveHintReady");
          stopMediaCleanup();
          closeLiveSessionCleanup();
          setIsRecording(false);
          return;
        }

        if (payload.type === "error") {
          setErrorMsg(localizeBackendMessage(payload.message, t));
          setLiveStatus(payload.recoverable ? "interrupted" : "idle");
          setLiveHintKey(
            payload.recoverable
              ? "voice.liveHintInterrupted"
              : "voice.liveHintDefault"
          );
          stopMediaCleanup();
          closeLiveSessionCleanup();
          setIsRecording(false);
        }
      };

      ws.onerror = () => {
        if (!liveStoppingRef.current) {
          setErrorMsg(t("errors.wsInterrupted"));
          setLiveStatus("interrupted");
          setLiveHintKey("voice.liveHintInterrupted");
        }
      };

      ws.onclose = () => {
        if (
          isRecording ||
          liveStatus === "finalizing" ||
          liveStatus === "connecting"
        ) {
          stopMediaCleanup();
          setIsRecording(false);
          if (!liveStoppingRef.current && liveStatus !== "interrupted") {
            setLiveStatus("idle");
          }
        }
        liveLockRef.current = false;
      };
    } catch {
      stopMediaCleanup();
      closeLiveSessionCleanup();
      setIsRecording(false);
      setLiveStatus("idle");
      setErrorMsg(t("errors.micAccessFailed"));
    }
  }

  function stopLiveStreaming() {
    if (liveStoppingRef.current) return;
    liveStoppingRef.current = true;
    setLiveStatus("finalizing");
    setLiveHintKey("voice.liveHintFinalizing");
    setIsRecording(false);

    if (pcmHandleRef.current) {
      pcmHandleRef.current.stop();
      pcmHandleRef.current = null;
    }
    stopMediaCleanup();

    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "stop" }));
    } else {
      closeLiveSessionCleanup();
      setLiveStatus("idle");
    }
  }

  // -------------------------------------------------------------------------
  // Mode B: Recorded / Uploaded Clip (Sarvam AI Saaras v4)
  // -------------------------------------------------------------------------
  async function startClipRecording() {
    setErrorMsg(null);
    setSaveSuccess(null);
    if (!navigator.mediaDevices?.getUserMedia) {
      setErrorMsg(t("errors.micUnavailable"));
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;

      const mimeCandidate = [
        "audio/webm;codecs=opus",
        "audio/webm",
        "audio/ogg;codecs=opus",
        "audio/mp4",
      ].find((m) => MediaRecorder.isTypeSupported(m));

      const recorder = mimeCandidate
        ? new MediaRecorder(stream, { mimeType: mimeCandidate })
        : new MediaRecorder(stream);

      chunksRef.current = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      recorder.onstop = () => {
        const finalMime = recorder.mimeType || "audio/webm";
        const ext = finalMime.includes("ogg")
          ? "ogg"
          : finalMime.includes("mp4")
          ? "m4a"
          : "webm";
        const blob = new Blob(chunksRef.current, { type: finalMime });
        if (audioPreviewUrl) URL.revokeObjectURL(audioPreviewUrl);
        setRecordedBlob(blob);
        setRecordedFilename(`voice_entry.${ext}`);
        setAudioPreviewUrl(URL.createObjectURL(blob));
        stopMediaCleanup();
        setIsRecording(false);
      };

      startWaveformAndTimer(stream);
      mediaRecorderRef.current = recorder;
      recorder.start(250);
      setIsRecording(true);
    } catch {
      stopMediaCleanup();
      setIsRecording(false);
      setErrorMsg(t("errors.micAccessFailed"));
    }
  }

  function stopClipRecording() {
    if (
      mediaRecorderRef.current &&
      mediaRecorderRef.current.state !== "inactive"
    ) {
      mediaRecorderRef.current.stop();
    }
  }

  function handleFileUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setErrorMsg(null);
    setSaveSuccess(null);
    if (audioPreviewUrl) URL.revokeObjectURL(audioPreviewUrl);
    setRecordedBlob(file);
    setRecordedFilename(file.name);
    setAudioPreviewUrl(URL.createObjectURL(file));
    setElapsedSeconds(0);
  }

  async function handleSarvamTranscribe() {
    if (!recordedBlob || isTranscribing) return;
    setErrorMsg(null);
    setSaveSuccess(null);
    setIsTranscribing(true);
    try {
      const res = await api.transcribeAudio(
        recordedBlob,
        recordedFilename,
        voiceLanguage,
        sttMode
      );
      setTranscript(res.transcript);
      setDetectedLanguageLabel(res.language_label);
      setConfidence(res.language_probability);
      setSttModeUsed(res.mode);
      setDuplicateSkipped(res.cached);
      setPendingRows([]);
      setGlobalUncertainty("");
      setValidation(null);
      lastExtractedTranscriptRef.current = "";
    } catch (err) {
      const raw = err instanceof Error ? err.message : "";
      setErrorMsg(
        raw ? localizeBackendMessage(raw, t) : t("errors.transcriptionFailed")
      );
    } finally {
      setIsTranscribing(false);
    }
  }

  // -------------------------------------------------------------------------
  // Shared Step 2 & 3: Gemini Flash Lite Extraction -> Editable Table -> Save
  // -------------------------------------------------------------------------
  async function handleExtract() {
    const trimmed = transcript.trim();
    if (!trimmed || isExtracting) return;
    if (
      lastExtractedTranscriptRef.current === trimmed &&
      pendingRows.length > 0
    ) {
      return;
    }

    setErrorMsg(null);
    setSaveSuccess(null);
    setIsExtracting(true);
    try {
      const res = await api.extractTransactions(trimmed);
      lastExtractedTranscriptRef.current = trimmed;
      setBatchId(res.batch_id);
      setGlobalUncertainty(res.global_uncertainty);
      setAllowDuplicate(false);
      const mappedRows: EditablePendingRow[] = res.transactions.map(
        (item, idx) => {
          const isFraction =
            item.amount_type === "FRACTION" ||
            item.transaction_type === "FRACTIONAL_PAYMENT";
          const rawNum = item.amount ?? item.amount_rupees ?? null;
          const idRes = item.identity_resolution;
          const isHigh =
            idRes?.confidence === "HIGH" && idRes.matched_customer !== null;
          const extracted = item.customer_name ?? "";
          return {
            local_id: `${res.batch_id}-${idx}`,
            include: true,
            customer_name: isHigh
              ? idRes.matched_customer!.name
              : extracted,
            extracted_name: extracted,
            selected_customer_id: isHigh ? idRes.matched_customer!.id : null,
            identity_decision: isHigh ? "use_existing" : "auto",
            save_alias: true,
            identity_resolution: idRes,
            type:
              item.transaction_type ??
              (isFraction ? "FRACTIONAL_PAYMENT" : "CREDIT_PURCHASE"),
            amount_rupees:
              !isFraction && rawNum !== null ? String(rawNum) : "",
            amount_type: isFraction ? "FRACTION" : "EXACT",
            numerator:
              item.numerator !== null && item.numerator !== undefined
                ? String(item.numerator)
                : "1",
            denominator:
              item.denominator !== null && item.denominator !== undefined
                ? String(item.denominator)
                : "2",
            fraction_base: item.fraction_base ?? "CURRENT_OUTSTANDING",
            description: item.description || "",
            is_uncertain: item.is_uncertain,
            reviewed_by_user: !item.is_uncertain,
            uncertainty_reason: item.uncertainty_reason || "",
            source_transcript: item.source_segment || res.original_transcript,
          };
        }
      );
      setPendingRows(mappedRows);
      const firstMediumIdx = mappedRows.findIndex(
        (r) => r.identity_resolution?.confidence === "MEDIUM"
      );
      setMatchDialogIdx(firstMediumIdx >= 0 ? firstMediumIdx : null);
      api
        .listCustomers()
        .then((cRes) => setKnownCustomers(cRes.customers))
        .catch(() => undefined);
    } catch (err) {
      const raw = err instanceof Error ? err.message : "";
      setErrorMsg(
        raw ? localizeBackendMessage(raw, t) : t("errors.extractionFailed")
      );
    } finally {
      setIsExtracting(false);
    }
  }

  function addManualRow() {
    setErrorMsg(null);
    setSaveSuccess(null);
    const activeBatch = batchId || crypto.randomUUID().replaceAll("-", "");
    if (!batchId) setBatchId(activeBatch);
    setPendingRows((prev) => [
      ...prev,
      {
        local_id: `manual-${Date.now()}-${prev.length}`,
        include: true,
        customer_name: "",
        extracted_name: "",
        selected_customer_id: null,
        identity_decision: "auto",
        save_alias: true,
        type: "CREDIT_PURCHASE",
        amount_rupees: "",
        amount_type: "EXACT",
        numerator: "1",
        denominator: "2",
        fraction_base: "CURRENT_OUTSTANDING",
        description: "",
        is_uncertain: false,
        reviewed_by_user: true,
        uncertainty_reason: "",
        source_transcript: transcript.trim() || t("transactions.sourceManual"),
      },
    ]);
  }

  function handleCancelDraft() {
    setPendingRows([]);
    setGlobalUncertainty("");
    setValidation(null);
    setBatchId("");
    setAllowDuplicate(false);
    lastExtractedTranscriptRef.current = "";
    setErrorMsg(null);
  }

  function updateRow(index: number, patch: Partial<EditablePendingRow>) {
    setPendingRows((prev) =>
      prev.map((row, idx) => (idx === index ? { ...row, ...patch } : row))
    );
  }

  function removeRow(index: number) {
    setPendingRows((prev) => prev.filter((_, idx) => idx !== index));
  }

  async function handleConfirmSave() {
    if (
      !batchId ||
      isSaving ||
      committedBatchIds.has(batchId) ||
      pendingRows.length === 0
    ) {
      return;
    }
    setErrorMsg(null);
    setIsSaving(true);
    try {
      const saved = await api.confirmTransactions(
        pendingRows,
        transcript,
        batchId,
        allowDuplicate
      );
      setCommittedBatchIds((prev) => new Set(prev).add(batchId));
      setSaveSuccess(saved);
      setPendingRows([]);
      setGlobalUncertainty("");
      setValidation(null);
      setBatchId("");
      setAllowDuplicate(false);
      setMatchDialogIdx(null);
      lastExtractedTranscriptRef.current = "";
      api
        .listCustomers()
        .then((cRes) => setKnownCustomers(cRes.customers))
        .catch(() => undefined);
      onTransactionsSaved();
    } catch (err) {
      const raw = err instanceof Error ? err.message : "";
      setErrorMsg(
        raw ? localizeBackendMessage(raw, t) : t("errors.saveFailed")
      );
    } finally {
      setIsSaving(false);
    }
  }

  function handleEngineSwitch(nextEngine: VoiceEngineMode) {
    if (
      isRecording ||
      liveStatus === "connecting" ||
      liveStatus === "finalizing"
    ) {
      return;
    }
    setErrorMsg(null);
    setEngineMode(nextEngine);
  }

  const micAction = () => {
    if (engineMode === "live") {
      if (isRecording) stopLiveStreaming();
      else startLiveStreaming();
    } else {
      if (isRecording) stopClipRecording();
      else startClipRecording();
    }
  };

  const liveBadgeText =
    liveStatus === "streaming"
      ? t("voice.statusLive")
      : liveStatus === "connecting"
      ? t("voice.statusConnecting")
      : liveStatus === "reconnecting"
      ? t("voice.statusReconnecting")
      : liveStatus === "finalizing"
      ? t("voice.statusFinalizing")
      : liveStatus === "interrupted"
      ? t("voice.statusDisconnected")
      : t("voice.statusIdle");

  const statusHeading =
    engineMode === "live"
      ? liveStatus === "streaming"
        ? t("voice.recordingLive")
        : liveStatus === "connecting"
        ? t("voice.connectingLive")
        : liveStatus === "reconnecting"
        ? t("voice.reconnecting")
        : liveStatus === "finalizing"
        ? t("voice.finalizing")
        : liveStatus === "interrupted"
        ? t("voice.interrupted")
        : t("voice.tapToRecord")
      : isRecording
      ? t("voice.recordingClip")
      : recordedBlob
      ? t("voice.clipReady")
      : t("voice.tapToRecord");

  return (
    <Card className="border-[#D8D4C5] bg-white">
      <CardHeader className="border-b border-[#ECEAE0] bg-[#FAF9F5] rounded-t-xl">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <CardTitle className="flex items-center gap-2 text-lg">
              <Mic className="h-5 w-5 text-[#39785B]" />
              {t("voice.title")}
            </CardTitle>
            <CardDescription>
              {engineMode === "live"
                ? t("voice.liveSubtitle")
                : t("voice.recordedSubtitle")}
            </CardDescription>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Engine Switcher */}
            <div className="flex flex-wrap items-center rounded-lg border border-[#D5D1C3] bg-white p-0.5">
              <button
                type="button"
                onClick={() => handleEngineSwitch("live")}
                disabled={isRecording}
                className={cn(
                  "flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-semibold transition-colors cursor-pointer",
                  engineMode === "live"
                    ? "bg-[#173D32] text-white"
                    : "text-[#5E6862] hover:bg-[#F6F5EF]"
                )}
              >
                <Radio className="h-3.5 w-3.5" />
                {t("voice.engineLive")}
              </button>
              <button
                type="button"
                onClick={() => handleEngineSwitch("recorded")}
                disabled={isRecording}
                className={cn(
                  "rounded-md px-2.5 py-1.5 text-xs font-semibold transition-colors cursor-pointer",
                  engineMode === "recorded"
                    ? "bg-[#173D32] text-white"
                    : "text-[#5E6862] hover:bg-[#F6F5EF]"
                )}
              >
                {t("voice.engineRecorded")}
              </button>
            </div>

            <select
              aria-label={t("voice.voiceLangLabel")}
              value={voiceLanguage}
              onChange={(e) =>
                onVoiceLanguageChange(e.target.value as LanguageOption)
              }
              disabled={isRecording}
              className="h-9 rounded-lg border border-[#D5D1C3] bg-white px-3 text-xs font-semibold text-[#173D32] focus:border-[#39785B] focus:outline-none cursor-pointer"
            >
              <option value="Auto">{t("voice.langAuto")}</option>
              <option value="Hindi">{t("voice.langHindi")}</option>
              <option value="Bengali">{t("voice.langBengali")}</option>
              <option value="English">{t("voice.langEnglish")}</option>
            </select>

            {engineMode === "recorded" && (
              <select
                aria-label={t("voice.sttModeLabel")}
                value={sttMode}
                onChange={(e) => setSttMode(e.target.value as SttModeOption)}
                className="h-9 rounded-lg border border-[#D5D1C3] bg-white px-3 text-xs font-medium text-[#282E2B] focus:border-[#39785B] focus:outline-none cursor-pointer"
              >
                <option value="auto">{t("voice.sttModeAuto")}</option>
                <option value="codemix">{t("voice.sttModeCodemix")}</option>
                <option value="transcribe">
                  {t("voice.sttModeTranscribe")}
                </option>
              </select>
            )}
          </div>
        </div>
      </CardHeader>

      <CardContent className={cn("space-y-5 pt-5", compact && "p-5")}>
        {/* Central Recording Deck */}
        <div className="rounded-xl border border-[#E2DFD2] bg-[#F6F5EF] p-5">
          <div className="flex flex-col items-center justify-between gap-5 md:flex-row">
            <div className="flex items-center gap-5">
              <div className="relative flex items-center justify-center">
                {isRecording && (
                  <span className="mic-pulse-ring absolute h-20 w-20 rounded-full bg-[#B91C1C]/25" />
                )}
                <button
                  type="button"
                  onClick={micAction}
                  disabled={
                    engineMode === "live" &&
                    (liveStatus === "connecting" || liveStatus === "finalizing")
                  }
                  className={cn(
                    "relative z-10 flex h-16 w-16 items-center justify-center rounded-full text-white shadow-md transition-transform active:scale-95 cursor-pointer disabled:opacity-60",
                    isRecording
                      ? "bg-[#B91C1C] hover:bg-[#991B1B]"
                      : "bg-[#173D32] hover:bg-[#1E4D3F]"
                  )}
                  aria-label={
                    isRecording
                      ? t("voice.stopAndFinalize")
                      : t("voice.tapToRecord")
                  }
                >
                  {liveStatus === "connecting" || liveStatus === "finalizing" ? (
                    <Loader2 className="h-6 w-6 animate-spin" />
                  ) : isRecording ? (
                    <Square className="h-6 w-6 fill-current" />
                  ) : (
                    <Mic className="h-7 w-7" />
                  )}
                </button>
              </div>

              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-bold text-[#173D32]">
                    {statusHeading}
                  </span>
                  {engineMode === "live" && (
                    <Badge
                      variant={
                        liveStatus === "streaming"
                          ? "success"
                          : liveStatus === "reconnecting" ||
                            liveStatus === "connecting" ||
                            liveStatus === "finalizing"
                          ? "amber"
                          : liveStatus === "interrupted"
                          ? "danger"
                          : "neutral"
                      }
                    >
                      {liveBadgeText}
                    </Badge>
                  )}
                </div>
                <div className="font-heading tabular-nums text-2xl font-extrabold text-[#173D32]">
                  {formatDuration(elapsedSeconds)}
                </div>
                <div className="text-xs text-[#5E6862]">
                  {engineMode === "live"
                    ? t(liveHintKey)
                    : isRecording
                    ? t("voice.clipHintRecording")
                    : recordedBlob
                    ? recordedFilename
                    : t("voice.clipHintUpload")}
                </div>
              </div>
            </div>

            {/* Animated Audio Waveform */}
            <div
              className="flex h-16 w-full flex-1 items-center justify-center gap-1 rounded-lg border border-[#E2DFD2] bg-white px-4 py-2 md:w-auto"
              aria-label="Audio waveform visualizer"
            >
              {waveform.map((heightPct, idx) => (
                <div
                  key={idx}
                  className={cn(
                    "w-1.5 rounded-full transition-all duration-100",
                    isRecording
                      ? idx % 3 === 0
                        ? "bg-[#D9A65A]"
                        : "bg-[#39785B]"
                      : "bg-[#D5D1C3]"
                  )}
                  style={{ height: `${heightPct}%` }}
                />
              ))}
            </div>

            {engineMode === "recorded" ? (
              <div className="flex flex-wrap items-center gap-2.5">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="audio/*,.wav,.mp3,.m4a,.ogg,.webm,.flac,.aac"
                  onChange={handleFileUpload}
                  className="hidden"
                />
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isRecording || isTranscribing}
                >
                  <Upload className="h-4 w-4" />
                  {t("voice.uploadAudio")}
                </Button>
                <Button
                  type="button"
                  variant="accent"
                  onClick={handleSarvamTranscribe}
                  disabled={
                    !recordedBlob ||
                    isRecording ||
                    isTranscribing ||
                    !sarvamReady
                  }
                >
                  {isTranscribing ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      {t("voice.transcribing")}
                    </>
                  ) : (
                    <>
                      <Sparkles className="h-4 w-4" />
                      {t("voice.transcribeClip")}
                    </>
                  )}
                </Button>
              </div>
            ) : (
              <div className="flex items-center gap-2">
                {isRecording ? (
                  <Button
                    type="button"
                    variant="destructive"
                    onClick={stopLiveStreaming}
                  >
                    <Square className="h-4 w-4 fill-current" />
                    {t("voice.stopAndFinalize")}
                  </Button>
                ) : (
                  <Button
                    type="button"
                    variant="accent"
                    onClick={startLiveStreaming}
                    disabled={
                      liveStatus === "connecting" ||
                      liveStatus === "finalizing" ||
                      !geminiReady
                    }
                  >
                    <Radio className="h-4 w-4" />
                    {t("voice.startLiveMic")}
                  </Button>
                )}
              </div>
            )}
          </div>

          {engineMode === "live" &&
            (isRecording ||
              liveStatus === "finalizing" ||
              liveStatus === "reconnecting" ||
              interimTranscript ||
              finalSegments.length > 0) && (
              <div className="mt-4 rounded-lg border border-[#D5D1C3] bg-white px-4 py-3 text-sm">
                <div className="mb-1 flex items-center justify-between text-xs font-semibold text-[#5E6862]">
                  <span>{t("voice.streamOutputHeader")}</span>
                  {liveStatus === "reconnecting" && (
                    <span className="flex items-center gap-1 text-[#9C681B]">
                      <WifiOff className="h-3.5 w-3.5" />{" "}
                      {t("voice.reconnecting")}
                    </span>
                  )}
                </div>
                <div className="min-h-[26px] leading-relaxed">
                  {finalSegments.length > 0 && (
                    <span className="font-medium text-[#173D32]">
                      {finalSegments.join(" ")}{" "}
                    </span>
                  )}
                  {interimTranscript && (
                    <span className="italic text-[#9C681B]">
                      {interimTranscript}
                    </span>
                  )}
                  {finalSegments.length === 0 && !interimTranscript && (
                    <span className="text-xs text-[#6B746F]">
                      {t("voice.listeningSpeech")}
                    </span>
                  )}
                </div>
              </div>
            )}

          {engineMode === "recorded" && audioPreviewUrl && (
            <div className="mt-4 flex items-center gap-3 border-t border-[#E2DFD2] pt-3">
              <span className="text-xs font-semibold text-[#5E6862]">
                {t("voice.previewLabel")}
              </span>
              <audio controls src={audioPreviewUrl} className="h-8 flex-1" />
            </div>
          )}
        </div>

        {/* Status / Error Alerts */}
        {errorMsg && (
          <div className="flex items-start gap-2.5 rounded-lg border border-[#DC2626]/30 bg-[#FEF2F2] px-4 py-3 text-sm text-[#991B1B]">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {saveSuccess && (
          <div className="space-y-2 rounded-lg border border-[#39785B]/35 bg-[#ECFDF5] px-4 py-3 text-sm text-[#173D32]">
            <div className="flex items-center gap-2 font-semibold">
              <CheckCircle2 className="h-4 w-4 text-[#39785B]" />
              {t("voice.savedSuccess", {
                count: saveSuccess.saved_count,
                batch: saveSuccess.batch_id.slice(0, 8),
              })}
            </div>
            {saveSuccess.created_customers.length > 0 && (
              <div className="text-xs text-[#265A42]">
                {t("voice.createdCustomers", {
                  names: saveSuccess.created_customers.join(", "),
                })}
              </div>
            )}
            {saveSuccess.advance_warnings.map((adv: AdvanceWarning, idx) => (
              <div
                key={idx}
                className="rounded-md border border-[#D9A65A] bg-[#FFFBEB] px-3 py-2 text-xs text-[#8A5A12]"
              >
                {t("voice.advanceRecorded", {
                  name: adv.customer_name,
                  prior: adv.prior_balance_formatted,
                  payment: adv.payment_formatted,
                  advance: adv.advance_formatted,
                })}
              </div>
            ))}
          </div>
        )}

        {/* Step 2: Final Transcript Review & Confirmation */}
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <label
                htmlFor="vk-transcript-box"
                className="font-heading text-sm font-bold text-[#173D32]"
              >
                {t("voice.transcriptLabel")}
              </label>
              {detectedLanguageLabel && (
                <Badge variant="success">
                  {detectedLanguageLabel}
                  {confidence !== null
                    ? ` • ${Math.round(confidence * 100)}%`
                    : ""}
                </Badge>
              )}
              {sttModeUsed && <Badge variant="neutral">{sttModeUsed}</Badge>}
              {duplicateSkipped && (
                <Badge variant="amber">{t("voice.cachedBadge")}</Badge>
              )}
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={addManualRow}
            >
              <Plus className="h-3.5 w-3.5" />
              {t("voice.addManualRow")}
            </Button>
          </div>

          <textarea
            id="vk-transcript-box"
            value={transcript}
            onChange={(e) => {
              setTranscript(e.target.value);
              lastExtractedTranscriptRef.current = "";
            }}
            rows={2}
            placeholder={t("voice.transcriptPlaceholder")}
            className="w-full rounded-lg border border-[#D5D1C3] bg-white px-3.5 py-2.5 text-sm text-[#282E2B] placeholder:text-[#7A847E] focus:border-[#39785B] focus:outline-none focus:ring-2 focus:ring-[#39785B]/25"
          />

          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-[#5E6862]">
              {t("voice.transcriptHint")}
            </span>
            <Button
              type="button"
              onClick={handleExtract}
              disabled={
                !transcript.trim() ||
                isExtracting ||
                isRecording ||
                !geminiReady
              }
            >
              {isExtracting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  {t("voice.extracting")}
                </>
              ) : (
                t("voice.confirmExtract")
              )}
            </Button>
          </div>
        </div>

        {globalUncertainty && (
          <div className="rounded-lg border border-[#D9A65A] bg-[#FFFBEB] px-4 py-2.5 text-xs text-[#8A5A12]">
            <strong>{t("voice.clarificationNeeded")}</strong>{" "}
            {globalUncertainty}
          </div>
        )}

        {/* Step 3: Editable Extracted Transaction Table */}
        {pendingRows.length > 0 && (
          <div className="space-y-4 border-t border-[#ECEAE0] pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="font-heading text-sm font-bold text-[#173D32]">
                {t("voice.proposedEntries", { count: pendingRows.length })}
              </h4>
              <span className="text-xs text-[#5E6862]">
                {t("voice.editBeforeSaving")}
              </span>
            </div>

            <div className="overflow-x-auto rounded-lg border border-[#E2DFD2]">
              <table className="w-full border-collapse text-left text-sm">
                <thead className="bg-[#F6F5EF] text-xs font-semibold text-[#5E6862]">
                  <tr>
                    <th className="px-3 py-2.5">{t("voice.colSave")}</th>
                    <th className="px-3 py-2.5">{t("voice.colCustomer")}</th>
                    <th className="px-3 py-2.5">{t("voice.colIdentity")}</th>
                    <th className="px-3 py-2.5">{t("voice.colType")}</th>
                    <th className="px-3 py-2.5">
                      {t("voice.colAmountOrFraction")}
                    </th>
                    <th className="px-3 py-2.5">{t("voice.colDescription")}</th>
                    <th className="px-3 py-2.5">
                      {t("voice.colVerification")}
                    </th>
                    <th className="px-3 py-2.5 text-right">
                      {t("voice.colRemove")}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#ECEAE0] bg-white">
                  {pendingRows.map((row, idx) => {
                    const isFraction =
                      row.type === "FRACTIONAL_PAYMENT" ||
                      row.amount_type === "FRACTION";
                    const includedNumber = row.include
                      ? pendingRows
                          .slice(0, idx + 1)
                          .filter((r) => r.include).length
                      : -1;
                    const valMatch = validation?.identity_matches?.find(
                      (m) => m.row === includedNumber
                    );
                    const effConfidence =
                      valMatch?.confidence ??
                      (row.identity_decision === "use_existing"
                        ? "HIGH"
                        : row.identity_decision === "create_new"
                        ? "LOW"
                        : row.identity_resolution?.confidence ?? "LOW");
                    const suggestedCand =
                      valMatch?.suggested_customer ??
                      row.identity_resolution?.matched_customer ??
                      null;
                    const candidates =
                      valMatch?.candidates?.length
                        ? valMatch.candidates
                        : row.identity_resolution?.candidates ?? [];
                    const selectValue =
                      row.identity_decision === "create_new"
                        ? "__create_new__"
                        : row.selected_customer_id !== null
                        ? `existing:${row.selected_customer_id}`
                        : valMatch?.suggested_customer &&
                          effConfidence === "HIGH"
                        ? `existing:${valMatch.suggested_customer.id}`
                        : "__auto__";
                    return (
                      <tr key={row.local_id} className="hover:bg-[#FAF9F5]">
                        <td className="px-3 py-2">
                          <input
                            type="checkbox"
                            checked={row.include}
                            onChange={(e) =>
                              updateRow(idx, { include: e.target.checked })
                            }
                            aria-label={`${t("voice.colSave")} ${idx + 1}`}
                            className="h-4 w-4 accent-[#173D32] cursor-pointer"
                          />
                        </td>
                        <td className="px-3 py-2 min-w-[155px]">
                          <Input
                            value={row.customer_name}
                            onChange={(e) =>
                              updateRow(idx, {
                                customer_name: e.target.value,
                                selected_customer_id: null,
                                identity_decision: "auto",
                              })
                            }
                            placeholder={t("voice.customerPlaceholder")}
                          />
                          {row.extracted_name &&
                            row.extracted_name !== row.customer_name && (
                              <div className="mt-1 text-[11px] text-[#5E6862]">
                                {t("voice.extractedLabel")}{" "}
                                <strong>{row.extracted_name}</strong>
                              </div>
                            )}
                        </td>
                        <td className="px-3 py-2 min-w-[215px]">
                          <div className="space-y-1.5">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {effConfidence === "HIGH" ? (
                                <Badge variant="success">
                                  {t("voice.matchExisting")}
                                </Badge>
                              ) : effConfidence === "MEDIUM" ? (
                                <Badge variant="amber">
                                  {t("voice.matchNeedsConfirm")}
                                </Badge>
                              ) : (
                                <Badge variant="neutral">
                                  {t("voice.matchNewCustomer")}
                                </Badge>
                              )}
                              {effConfidence === "MEDIUM" && (
                                <button
                                  type="button"
                                  onClick={() => setMatchDialogIdx(idx)}
                                  className="text-xs font-semibold text-[#173D32] underline hover:text-[#39785B] cursor-pointer"
                                >
                                  {t("voice.reviewMatchBtn")}
                                </button>
                              )}
                            </div>

                            {suggestedCand && effConfidence !== "LOW" && (
                              <div className="text-[11px] text-[#4E5752]">
                                {t("voice.suggestedLabel")}{" "}
                                <strong>{suggestedCand.name}</strong>
                              </div>
                            )}

                            <select
                              aria-label={`${t("voice.colIdentity")} ${idx + 1}`}
                              value={selectValue}
                              onChange={(e) => {
                                const val = e.target.value;
                                if (val === "__create_new__") {
                                  updateRow(idx, {
                                    identity_decision: "create_new",
                                    selected_customer_id: null,
                                    customer_name:
                                      row.extracted_name || row.customer_name,
                                  });
                                } else if (val.startsWith("existing:")) {
                                  const cid = Number(val.slice("existing:".length));
                                  const chosen =
                                    knownCustomers.find((c) => c.id === cid) ??
                                    candidates.find((c) => c.id === cid);
                                  updateRow(idx, {
                                    identity_decision: "use_existing",
                                    selected_customer_id: cid,
                                    customer_name: chosen
                                      ? chosen.name
                                      : row.customer_name,
                                    save_alias: true,
                                  });
                                } else {
                                  updateRow(idx, {
                                    identity_decision: "auto",
                                    selected_customer_id: null,
                                  });
                                }
                              }}
                              className="h-8 w-full rounded-md border border-[#D5D1C3] bg-white px-2 text-xs text-[#282E2B] focus:border-[#39785B] focus:outline-none"
                            >
                              <option value="__auto__">
                                {t("voice.chooseCustomerPlaceholder")}
                              </option>
                              {knownCustomers.map((c) => (
                                <option key={c.id} value={`existing:${c.id}`}>
                                  {c.name}
                                </option>
                              ))}
                              {candidates
                                .filter(
                                  (cand) =>
                                    !knownCustomers.some((k) => k.id === cand.id)
                                )
                                .map((cand) => (
                                  <option
                                    key={`cand-${cand.id}`}
                                    value={`existing:${cand.id}`}
                                  >
                                    {cand.name}
                                  </option>
                                ))}
                              <option value="__create_new__">
                                {t("voice.createNewOption", {
                                  name:
                                    row.extracted_name ||
                                    row.customer_name ||
                                    "New",
                                })}
                              </option>
                            </select>
                          </div>
                        </td>
                        <td className="px-3 py-2 min-w-[185px]">
                          <select
                            value={row.type}
                            onChange={(e) => {
                              const nextType = e.target.value as TransactionType;
                              const nextAmountType: AmountType =
                                nextType === "FRACTIONAL_PAYMENT"
                                  ? "FRACTION"
                                  : "EXACT";
                              updateRow(idx, {
                                type: nextType,
                                amount_type: nextAmountType,
                              });
                            }}
                            className="h-9 w-full rounded-lg border border-[#D5D1C3] bg-white px-2.5 text-sm text-[#282E2B] focus:border-[#39785B] focus:outline-none"
                          >
                            <option value="CREDIT_PURCHASE">
                              {t("txTypes.CREDIT_PURCHASE")}
                            </option>
                            <option value="PAYMENT">
                              {t("txTypes.PAYMENT")}
                            </option>
                            <option value="FRACTIONAL_PAYMENT">
                              {t("txTypes.FRACTIONAL_PAYMENT")}
                            </option>
                            <option value="ADVANCE_DEPOSIT">
                              {t("txTypes.ADVANCE_DEPOSIT")}
                            </option>
                            <option value="ADVANCE_ADJUSTMENT">
                              {t("txTypes.ADVANCE_ADJUSTMENT")}
                            </option>
                            <option value="opening_balance">
                              {t("txTypes.opening_balance")}
                            </option>
                          </select>
                        </td>
                        <td className="px-3 py-2 min-w-[205px]">
                          {isFraction ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <Input
                                type="number"
                                min="1"
                                max="100"
                                value={row.numerator}
                                onChange={(e) =>
                                  updateRow(idx, { numerator: e.target.value })
                                }
                                aria-label={`Numerator ${idx + 1}`}
                                className="w-14 tabular-nums px-2"
                              />
                              <span className="font-bold text-[#5E6862]">/</span>
                              <Input
                                type="number"
                                min="1"
                                max="100"
                                value={row.denominator}
                                onChange={(e) =>
                                  updateRow(idx, {
                                    denominator: e.target.value,
                                  })
                                }
                                aria-label={`Denominator ${idx + 1}`}
                                className="w-14 tabular-nums px-2"
                              />
                              <select
                                value={row.fraction_base}
                                onChange={(e) =>
                                  updateRow(idx, {
                                    fraction_base: e.target
                                      .value as FractionBase,
                                  })
                                }
                                className="h-9 rounded-lg border border-[#D5D1C3] bg-white px-2 text-xs text-[#282E2B]"
                              >
                                <option value="CURRENT_OUTSTANDING">
                                  {t("voice.baseCurrentDue")}
                                </option>
                                <option value="ORIGINAL_CREDIT">
                                  {t("voice.baseOriginalCredit")}
                                </option>
                              </select>
                            </div>
                          ) : (
                            <Input
                              type="number"
                              min="0.01"
                              step="0.01"
                              value={row.amount_rupees}
                              onChange={(e) =>
                                updateRow(idx, {
                                  amount_rupees: e.target.value,
                                })
                              }
                              placeholder="0.00"
                              className="tabular-nums"
                            />
                          )}
                        </td>
                        <td className="px-3 py-2 min-w-[160px]">
                          <Input
                            value={row.description}
                            onChange={(e) =>
                              updateRow(idx, { description: e.target.value })
                            }
                            placeholder={t("voice.notePlaceholder")}
                          />
                        </td>
                        <td className="px-3 py-2 min-w-[165px]">
                          {row.is_uncertain ? (
                            <label className="flex items-start gap-2 text-xs text-[#8A5A12] cursor-pointer">
                              <input
                                type="checkbox"
                                checked={row.reviewed_by_user}
                                onChange={(e) =>
                                  updateRow(idx, {
                                    reviewed_by_user: e.target.checked,
                                  })
                                }
                                className="mt-0.5 h-4 w-4 accent-[#173D32]"
                              />
                              <span>
                                {row.reviewed_by_user
                                  ? t("voice.verified")
                                  : t("voice.markReviewed")}
                                {row.uncertainty_reason && (
                                  <span className="block text-[11px] text-[#5E6862]">
                                    {row.uncertainty_reason}
                                  </span>
                                )}
                              </span>
                            </label>
                          ) : (
                            <Badge variant="success">
                              {t("voice.clearStatus")}
                            </Badge>
                          )}
                        </td>
                        <td className="px-3 py-2 text-right">
                          <button
                            type="button"
                            onClick={() => removeRow(idx)}
                            className="rounded-md p-1.5 text-[#7A847E] hover:bg-[#FEF2F2] hover:text-[#B91C1C] cursor-pointer"
                            aria-label={`${t("voice.colRemove")} ${idx + 1}`}
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Python-Computed Confirmation Breakdown Cards */}
            {validation &&
              validation.previews &&
              validation.previews.length > 0 && (
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  {validation.previews.map((prev) => {
                    const isPurchase =
                      prev.transaction_type === "CREDIT_PURCHASE" ||
                      prev.transaction_type === "credit";
                    const isPayment =
                      prev.transaction_type === "PAYMENT" ||
                      prev.transaction_type === "payment" ||
                      prev.transaction_type === "FRACTIONAL_PAYMENT";
                    const formattedAmt = formatCurrencyPaise(
                      prev.amount_paise,
                      uiLanguage
                    );
                    return (
                      <div
                        key={prev.row}
                        className="rounded-xl border border-[#D8D4C5] bg-[#FAF9F5] p-4 text-xs"
                      >
                        <div className="mb-2 flex items-center justify-between gap-2 border-b border-[#E2DFD2] pb-2">
                          <div>
                            <span className="font-heading text-sm font-bold text-[#173D32]">
                              {t("voice.labelCustomer", {
                                name: prev.customer_name,
                              })}
                            </span>
                            <div className="text-[#5E6862]">
                              {t("voice.labelTransaction")}{" "}
                              <strong>
                                {t(`txTypes.${prev.transaction_type}`)}
                                {prev.amount_type === "FRACTION" &&
                                prev.numerator &&
                                prev.denominator
                                  ? ` (${prev.numerator}/${prev.denominator})`
                                  : ""}
                              </strong>
                              {prev.description ? ` — ${prev.description}` : ""}
                            </div>
                          </div>
                          <Badge variant={isPurchase ? "amber" : "success"}>
                            {formattedAmt}
                          </Badge>
                        </div>

                        {prev.amount_type === "FRACTION" &&
                          prev.base_amount_formatted && (
                            <div className="mb-2 rounded border border-[#ECEAE0] bg-white px-2.5 py-1.5 text-xs text-[#3B443F]">
                              {t("voice.computedInPython")}{" "}
                              <strong>
                                {prev.base_amount_formatted} × {prev.numerator}/
                                {prev.denominator} = {formattedAmt}
                              </strong>{" "}
                              (
                              {prev.fraction_base === "ORIGINAL_CREDIT"
                                ? t("voice.baseOriginalCredit")
                                : t("voice.baseCurrentDue")}
                              )
                            </div>
                          )}

                        <div className="grid grid-cols-2 gap-y-1.5 text-[#3B443F]">
                          {isPurchase ? (
                            <>
                              <span>{t("voice.labelPurchaseAmount")}</span>
                              <span className="tabular-nums text-right font-semibold">
                                {formattedAmt}
                              </span>
                              <span>{t("voice.labelAdvanceUsed")}</span>
                              <span className="tabular-nums text-right font-semibold text-[#265A42]">
                                {formatCurrencyPaise(
                                  prev.advance_used_paise,
                                  uiLanguage
                                )}
                              </span>
                            </>
                          ) : isPayment ? (
                            <>
                              <span>{t("voice.labelPaymentAmount")}</span>
                              <span className="tabular-nums text-right font-semibold">
                                {formattedAmt}
                              </span>
                              <span>{t("voice.labelAllocatedOutstanding")}</span>
                              <span className="tabular-nums text-right font-semibold text-[#173D32]">
                                {formatCurrencyPaise(
                                  prev.payment_allocated_paise,
                                  uiLanguage
                                )}
                              </span>
                              <span>{t("voice.labelAddedAdvance")}</span>
                              <span className="tabular-nums text-right font-semibold text-[#265A42]">
                                {formatCurrencyPaise(
                                  prev.advance_added_paise,
                                  uiLanguage
                                )}
                              </span>
                            </>
                          ) : (
                            <>
                              <span>{t("voice.labelEntryAmount")}</span>
                              <span className="tabular-nums text-right font-semibold">
                                {formattedAmt}
                              </span>
                            </>
                          )}
                          <span className="border-t border-[#E2DFD2] pt-1 font-semibold text-[#173D32]">
                            {t("voice.labelNewOutstanding")}
                          </span>
                          <span className="tabular-nums border-t border-[#E2DFD2] pt-1 text-right font-bold text-[#173D32]">
                            {prev.new_outstanding_formatted}
                          </span>
                          <span className="font-semibold text-[#265A42]">
                            {t("voice.labelRemainingAdvance")}
                          </span>
                          <span className="tabular-nums text-right font-bold text-[#265A42]">
                            {prev.new_advance_formatted}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

            {validation && (
              <div className="space-y-2">
                {validation.new_customers.length > 0 && (
                  <div className="rounded-lg border border-[#39785B]/25 bg-[#F0F7F3] px-3.5 py-2 text-xs text-[#173D32]">
                    {t("voice.newCustomersNotice")}{" "}
                    <strong>{validation.new_customers.join(", ")}</strong>
                  </div>
                )}
                {validation.advance_warnings.map((adv, idx) => (
                  <div
                    key={idx}
                    className="rounded-lg border border-[#D9A65A] bg-[#FFFBEB] px-3.5 py-2.5 text-xs text-[#8A5A12]"
                  >
                    {t("voice.overpaymentNotice", {
                      name: adv.customer_name,
                      allocated: adv.payment_allocated_formatted ?? "₹0",
                      added: adv.advance_added_formatted ?? adv.advance_formatted,
                    })}
                  </div>
                ))}
                {validation.duplicate_warnings.length > 0 && (
                  <div className="space-y-2 rounded-lg border border-[#D9A65A] bg-[#FFFBEB] px-3.5 py-2.5 text-xs text-[#8A5A12]">
                    {validation.duplicate_warnings.map((d, idx) => (
                      <div key={idx}>
                        {t("voice.possibleDuplicate", {
                          row: d.row,
                          name: d.customer_name,
                          type: t(`txTypes.${d.type}`),
                          amount: formatCurrencyPaise(d.amount_paise, uiLanguage),
                          time: d.existing_created_at,
                        })}
                      </div>
                    ))}
                    <label className="flex items-center gap-2 font-semibold text-[#173D32] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={allowDuplicate}
                        onChange={(e) => setAllowDuplicate(e.target.checked)}
                        className="h-4 w-4 accent-[#173D32]"
                      />
                      {t("voice.confirmDuplicateCheckbox")}
                    </label>
                  </div>
                )}
                {validation.blocking_errors.map((err, idx) => (
                  <div
                    key={idx}
                    className="rounded-lg border border-[#DC2626]/30 bg-[#FEF2F2] px-3.5 py-2 text-xs text-[#991B1B]"
                  >
                    {localizeBackendMessage(err, t)}
                  </div>
                ))}
              </div>
            )}

            <div className="flex flex-wrap justify-end gap-2.5">
              <Button
                type="button"
                variant="outline"
                size="lg"
                onClick={handleCancelDraft}
                disabled={isSaving}
              >
                {t("voice.cancel")}
              </Button>
              <Button
                type="button"
                size="lg"
                onClick={handleConfirmSave}
                disabled={
                  isSaving ||
                  !validation?.is_ready_to_save ||
                  committedBatchIds.has(batchId)
                }
              >
                {isSaving ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    {t("voice.savingLedger")}
                  </>
                ) : (
                  <>
                    <CheckCircle2 className="h-4 w-4" />
                    {t("voice.confirmAndSave")}
                  </>
                )}
              </Button>
            </div>
          </div>
        )}

        {/* Medium-Confidence Customer Identity Confirmation Dialog */}
        <Dialog
          open={
            matchDialogIdx !== null && pendingRows[matchDialogIdx] !== undefined
          }
          onOpenChange={(open) => {
            if (!open) setMatchDialogIdx(null);
          }}
        >
          <DialogContent>
            {matchDialogIdx !== null &&
              pendingRows[matchDialogIdx] !== undefined &&
              (() => {
                const targetRow = pendingRows[matchDialogIdx];
                const includedNumber = targetRow.include
                  ? pendingRows
                      .slice(0, matchDialogIdx + 1)
                      .filter((r) => r.include).length
                  : -1;
                const valMatch = validation?.identity_matches?.find(
                  (m) => m.row === includedNumber
                );
                const cands =
                  valMatch?.candidates?.length
                    ? valMatch.candidates
                    : targetRow.identity_resolution?.candidates ?? [];
                const displayExtracted =
                  targetRow.extracted_name || targetRow.customer_name;
                return (
                  <>
                    <DialogHeader>
                      <DialogTitle>{t("voice.matchDialogTitle")}</DialogTitle>
                      <p className="text-xs text-[#5E6862]">
                        {t("voice.matchDialogDesc", {
                          extracted: displayExtracted,
                        })}
                      </p>
                    </DialogHeader>
                    <div className="space-y-3 py-2">
                      {cands.map((cand) => {
                        const summaryMatch = knownCustomers.find(
                          (k) => k.id === cand.id
                        );
                        const outPaise =
                          summaryMatch?.outstanding_paise ??
                          cand.outstanding_paise ??
                          0;
                        const advPaise =
                          summaryMatch?.advance_paise ?? cand.advance_paise ?? 0;
                        return (
                          <div
                            key={cand.id}
                            className="flex items-center justify-between gap-3 rounded-lg border border-[#D5D1C3] bg-[#FAF9F5] p-3"
                          >
                            <div>
                              <div className="font-semibold text-[#173D32]">
                                {cand.name}
                              </div>
                              <div className="text-xs text-[#5E6862]">
                                {t("customers.outLabel")}{" "}
                                {formatCurrencyPaise(outPaise, uiLanguage)} •{" "}
                                {t("customers.advLabel")}{" "}
                                {formatCurrencyPaise(advPaise, uiLanguage)}
                              </div>
                            </div>
                            <Button
                              type="button"
                              size="sm"
                              onClick={() => {
                                updateRow(matchDialogIdx, {
                                  identity_decision: "use_existing",
                                  selected_customer_id: cand.id,
                                  customer_name: cand.name,
                                  save_alias: true,
                                });
                                setMatchDialogIdx(null);
                              }}
                            >
                              {t("voice.matchDialogUseExisting")}
                            </Button>
                          </div>
                        );
                      })}
                      <p className="text-xs text-[#5E6862]">
                        {t("voice.matchDialogSaveAliasNote", {
                          extracted: displayExtracted,
                        })}
                      </p>
                      <div className="flex justify-end gap-2 border-t border-[#ECEAE0] pt-3">
                        <Button
                          type="button"
                          variant="outline"
                          onClick={() => {
                            updateRow(matchDialogIdx, {
                              identity_decision: "create_new",
                              selected_customer_id: null,
                              customer_name: displayExtracted,
                            });
                            setMatchDialogIdx(null);
                          }}
                        >
                          {t("voice.matchDialogCreateNew")}
                        </Button>
                      </div>
                    </div>
                  </>
                );
              })()}
          </DialogContent>
        </Dialog>
      </CardContent>
    </Card>
  );
}
