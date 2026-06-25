"""
worker-whisper (faster-whisper) — MESMO modelo `medium`, motor CTranslate2 (int8).
API idêntica ao main.py original (/transcribe, /health, auth X-API-Key).
Roda na CPU (libera a GPU pro SER/visão). Concorrência: endpoint síncrono
(threadpool do FastAPI) + num_workers do CTranslate2 → várias transcrições juntas.

Env:
  WHISPER_MODEL    medium (padrão)         WHISPER_DEVICE   cpu | cuda (padrão cpu)
  WHISPER_COMPUTE  int8 (padrão)           WHISPER_CPU_THREADS  4 (padrão)
  WHISPER_NUM_WORKERS  2 (padrão)          API_KEY / PORT
"""
import io, os, time
import numpy as np
import soundfile as sf
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import JSONResponse
from faster_whisper import WhisperModel

MODEL_NAME = os.environ.get("WHISPER_MODEL", "medium")
DEVICE     = os.environ.get("WHISPER_DEVICE", "cpu")
COMPUTE    = os.environ.get("WHISPER_COMPUTE", "int8")
CPU_THREADS= int(os.environ.get("WHISPER_CPU_THREADS", "4"))
NUM_WORKERS= int(os.environ.get("WHISPER_NUM_WORKERS", "2"))
# Vazão: beam_size=1 ≈ 1.5-2x mais rápido que 5 (perda mínima de acurácia);
# vad_filter pula trechos de silêncio — ganho enorme em telefonia (muito silêncio/espera).
# Defaults preservam o comportamento antigo; o deploy (docker-compose) opta pelos valores rápidos.
BEAM_SIZE  = int(os.environ.get("WHISPER_BEAM_SIZE", "5"))
VAD_FILTER = os.environ.get("WHISPER_VAD", "0").strip().lower() in ("1", "true", "yes")
API_KEY    = os.environ.get("API_KEY", "").strip()

print(f"[worker-whisper/fw] Carregando '{MODEL_NAME}' device={DEVICE} compute={COMPUTE} "
      f"cpu_threads={CPU_THREADS} num_workers={NUM_WORKERS} beam_size={BEAM_SIZE} "
      f"vad_filter={VAD_FILTER}...", flush=True)
t0 = time.time()
model = WhisperModel(MODEL_NAME, device=DEVICE, compute_type=COMPUTE,
                     cpu_threads=CPU_THREADS, num_workers=NUM_WORKERS)
print(f"[worker-whisper/fw] Pronto em {time.time()-t0:.1f}s", flush=True)

app = FastAPI(title="worker-whisper (faster-whisper)", version="2.0.0")

@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    if request.url.path in ("/health", "/docs", "/openapi.json"):
        return await call_next(request)
    if API_KEY and request.headers.get("X-API-Key", "") != API_KEY:
        return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
    return await call_next(request)

@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL_NAME, "device": DEVICE, "engine": "faster-whisper", "compute": COMPUTE}

@app.post("/transcribe")
def transcribe(audio: UploadFile = File(...), language: str = Form("pt")):
    # SÍNCRONO de propósito: FastAPI roda em threadpool → requests concorrentes não
    # bloqueiam o loop; o CTranslate2 (num_workers) paraleliza as transcrições.
    t_start = time.time()
    raw = audio.file.read()
    try:
        audio_np, sr = sf.read(io.BytesIO(raw), always_2d=False)
        audio_np = np.asarray(audio_np, dtype=np.float32)
        if audio_np.ndim == 2:
            audio_np = np.mean(audio_np, axis=1).astype(np.float32)
    except Exception as e:
        print(f"[transcribe/fw][ERRO 422] decode falhou ({len(raw)} bytes): {e}", flush=True)
        raise HTTPException(status_code=422, detail=f"Erro ao decodificar áudio: {e}")
    if sr != 16000:
        from scipy.signal import resample_poly
        import math
        g = math.gcd(int(sr), 16000)
        audio_np = resample_poly(audio_np, 16000 // g, int(sr) // g).astype(np.float32)
    try:
        segments, info = model.transcribe(audio_np, language=language,
                                          beam_size=BEAM_SIZE, vad_filter=VAD_FILTER)
        text = " ".join(s.text for s in segments).strip()
    except Exception as e:
        print(f"[transcribe/fw][ERRO 500] transcrição falhou ({len(audio_np)/16000:.1f}s áudio): {e}", flush=True)
        raise HTTPException(status_code=500, detail=f"Erro na transcrição: {e}")
    elapsed_ms = round((time.time() - t_start) * 1000)
    print(f"[transcribe/fw] {len(audio_np)/16000:.1f}s áudio | {elapsed_ms}ms | '{text[:80]}'", flush=True)
    return {"text": text, "language": getattr(info, "language", language), "elapsed_ms": elapsed_ms}
