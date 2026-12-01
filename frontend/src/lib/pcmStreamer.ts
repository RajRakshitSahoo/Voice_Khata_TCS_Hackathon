/**
 * Browser microphone PCM capture & downsampler for Gemini 3.5 Transcribe Live.
 * Captures mono audio from MediaStream, resamples to 16,000 Hz, and encodes
 * 16-bit signed little-endian PCM chunks (~100ms frames).
 */

export const TARGET_SAMPLE_RATE = 16000;

export function downsampleToPcm16(
  input: Float32Array,
  inputSampleRate: number,
  targetSampleRate: number = TARGET_SAMPLE_RATE
): ArrayBuffer {
  if (inputSampleRate === targetSampleRate) {
    const out = new Int16Array(input.length);
    for (let i = 0; i < input.length; i++) {
      const clamped = Math.max(-1, Math.min(1, input[i]));
      out[i] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    }
    return out.buffer;
  }

  const ratio = inputSampleRate / targetSampleRate;
  const newLength = Math.max(1, Math.round(input.length / ratio));
  const out = new Int16Array(newLength);

  let offsetResult = 0;
  let offsetBuffer = 0;
  while (offsetResult < newLength) {
    const nextOffsetBuffer = Math.min(
      input.length,
      Math.round((offsetResult + 1) * ratio)
    );
    let accum = 0;
    let count = 0;
    for (let i = offsetBuffer; i < nextOffsetBuffer; i++) {
      accum += input[i];
      count++;
    }
    const sample = count > 0 ? accum / count : 0;
    const clamped = Math.max(-1, Math.min(1, sample));
    out[offsetResult] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    offsetResult++;
    offsetBuffer = nextOffsetBuffer;
  }
  return out.buffer;
}

export function buildLiveWebSocketUrl(
  languageHint: string,
  sessionId: string
): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const host = window.location.host;
  const params = new URLSearchParams({
    language_hint: languageHint,
    session_id: sessionId,
  });
  return `${proto}//${host}/api/voice/live?${params.toString()}`;
}

export interface PcmMicHandle {
  stop: () => void;
}

const WORKLET_CODE = `
class PcmCaptureProcessor extends AudioWorkletProcessor {
  process(inputs) {
    const input = inputs[0];
    if (input && input[0] && input[0].length > 0) {
      this.port.postMessage(input[0].slice());
    }
    return true;
  }
}
registerProcessor("pcm-capture-processor", PcmCaptureProcessor);
`;

export async function startPcmMicCapture(
  stream: MediaStream,
  audioCtx: AudioContext,
  onPcmChunk: (pcmBuffer: ArrayBuffer) => void
): Promise<PcmMicHandle> {
  const source = audioCtx.createMediaStreamSource(stream);
  const inputRate = audioCtx.sampleRate;
  const bufferSamples: Float32Array[] = [];
  let accumulated = 0;
  // ~100ms worth of samples at native sample rate
  const flushThreshold = Math.max(1024, Math.floor(inputRate * 0.1));

  const pushSamples = (chunk: Float32Array) => {
    bufferSamples.push(chunk);
    accumulated += chunk.length;
    if (accumulated >= flushThreshold) {
      const merged = new Float32Array(accumulated);
      let offset = 0;
      for (const b of bufferSamples) {
        merged.set(b, offset);
        offset += b.length;
      }
      bufferSamples.length = 0;
      accumulated = 0;
      onPcmChunk(downsampleToPcm16(merged, inputRate, TARGET_SAMPLE_RATE));
    }
  };

  let cleanupNode: () => void;

  if (audioCtx.audioWorklet) {
    try {
      const blob = new Blob([WORKLET_CODE], { type: "application/javascript" });
      const workletUrl = URL.createObjectURL(blob);
      await audioCtx.audioWorklet.addModule(workletUrl);
      URL.revokeObjectURL(workletUrl);

      const workletNode = new AudioWorkletNode(audioCtx, "pcm-capture-processor");
      const silentGain = audioCtx.createGain();
      silentGain.gain.value = 0;
      workletNode.port.onmessage = (ev: MessageEvent<Float32Array>) => {
        if (ev.data) pushSamples(ev.data);
      };
      source.connect(workletNode);
      workletNode.connect(silentGain);
      silentGain.connect(audioCtx.destination);

      cleanupNode = () => {
        workletNode.port.onmessage = null;
        workletNode.disconnect();
        silentGain.disconnect();
        source.disconnect();
      };
      return {
        stop: () => {
          if (accumulated > 0) {
            const merged = new Float32Array(accumulated);
            let offset = 0;
            for (const b of bufferSamples) {
              merged.set(b, offset);
              offset += b.length;
            }
            bufferSamples.length = 0;
            accumulated = 0;
            onPcmChunk(downsampleToPcm16(merged, inputRate, TARGET_SAMPLE_RATE));
          }
          cleanupNode();
        },
      };
    } catch {
      // Fall through to ScriptProcessorNode if AudioWorklet is unavailable
    }
  }

  const scriptNode = audioCtx.createScriptProcessor(4096, 1, 1);
  const silentGain = audioCtx.createGain();
  silentGain.gain.value = 0;
  scriptNode.onaudioprocess = (ev) => {
    const channelData = ev.inputBuffer.getChannelData(0);
    pushSamples(new Float32Array(channelData));
  };
  source.connect(scriptNode);
  scriptNode.connect(silentGain);
  silentGain.connect(audioCtx.destination);

  return {
    stop: () => {
      if (accumulated > 0) {
        const merged = new Float32Array(accumulated);
        let offset = 0;
        for (const b of bufferSamples) {
          merged.set(b, offset);
          offset += b.length;
        }
        bufferSamples.length = 0;
        accumulated = 0;
        onPcmChunk(downsampleToPcm16(merged, inputRate, TARGET_SAMPLE_RATE));
      }
      scriptNode.onaudioprocess = null;
      scriptNode.disconnect();
      silentGain.disconnect();
      source.disconnect();
    },
  };
}
