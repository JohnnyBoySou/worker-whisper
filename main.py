"""
worker-whisper/main.py
----------------------
Serviço local de transcrição via Whisper + GPU.
Expõe POST /transcribe que recebe áudio e retorna texto.

Uso:
  uvicorn main:app --host 0.0.0.0 --port 8765

Env vars:
  WHISPER_MODEL      → tiny | base | small | medium | large (padrão: large)
  WHISPER_DEVICE     → cuda | cpu (padrão: cuda)
  API_KEY            → chave de autenticação (obrigatório em produção)
  PORT               → porta (padrão: 8765)
"""

import io
import os
import time

import numpy as np
import soundfile as sf
import whisper
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import JSONResponse

# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------

MODEL_NAME = os.environ.get("WHISPER_MODEL", "large")
DEVICE     = os.environ.get("WHISPER_DEVICE", "cuda")
API_KEY    = os.environ.get("API_KEY", "").strip()

print(f"[worker-whisper] Carregando modelo '{MODEL_NAME}' no device '{DEVICE}'...")
t0 = time.time()
model = whisper.load_model(MODEL_NAME, device=DEVICE)
print(f"[worker-whisper] Modelo pronto em {time.time() - t0:.1f}s")

app = FastAPI(
    title="worker-whisper",
    version="1.0.0",
    description=(
        "Serviço de transcrição de áudio usando OpenAI Whisper com aceleração GPU.\n\n"
        "Recebe arquivos de áudio (WAV, MP3, OGG, FLAC) e retorna a transcrição em texto.\n\n"
        "**Autenticação:** se `API_KEY` estiver configurado, todas as requisições "
        "(exceto `/health` e `/docs`) exigem o header `X-API-Key`."
    ),
)


# ---------------------------------------------------------------------------
# Auth middleware
# ---------------------------------------------------------------------------

@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    if request.url.path in ("/health", "/docs", "/openapi.json"):
        return await call_next(request)
    if API_KEY:
        key = request.headers.get("X-API-Key", "")
        if key != API_KEY:
            return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
    return await call_next(request)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get(
    "/health",
    summary="Health check",
    description="Verifica se o serviço está ativo e retorna o modelo e device em uso.",
    response_description="Status do serviço",
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "status": "ok",
                        "model": "large",
                        "device": "cuda",
                    }
                }
            }
        }
    },
)
def health():
    return {
        "status": "ok",
        "model": MODEL_NAME,
        "device": DEVICE,
    }


@app.post(
    "/transcribe",
    summary="Transcrever áudio",
    response_description="Texto transcrito com metadados",
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "text": "Olá, tudo bem?",
                        "language": "pt",
                        "elapsed_ms": 320,
                    }
                }
            }
        },
        401: {
            "description": "API_KEY configurado e header X-API-Key ausente ou inválido",
            "content": {
                "application/json": {
                    "example": {"detail": "Unauthorized"}
                }
            },
        },
        422: {
            "description": "Arquivo de áudio inválido ou corrompido",
            "content": {
                "application/json": {
                    "example": {"detail": "Erro ao decodificar áudio: ..."}
                }
            },
        },
        500: {
            "description": "Erro interno na transcrição",
            "content": {
                "application/json": {
                    "example": {"detail": "Erro na transcrição: ..."}
                }
            },
        },
    },
)
async def transcribe(
    audio: UploadFile = File(..., description="Arquivo de áudio (WAV, MP3, OGG, FLAC)"),
    language: str = Form("pt", description="Código do idioma ISO 639-1 (ex: pt, en, es)"),
):
    """
    Recebe um arquivo de áudio e retorna a transcrição usando Whisper.

    O áudio é convertido para mono 16kHz internamente. Suporta qualquer formato
    que o ffmpeg/soundfile consiga decodificar.
    """
    t_start = time.time()

    raw = await audio.read()
    try:
        audio_np, sr = sf.read(io.BytesIO(raw), always_2d=False)
        audio_np = np.asarray(audio_np, dtype=np.float32)
        if audio_np.ndim == 2:
            audio_np = np.mean(audio_np, axis=1).astype(np.float32)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Erro ao decodificar áudio: {e}")

    # Whisper espera float32 mono 16 kHz
    if sr != 16000:
        from scipy.signal import resample_poly
        import math
        g = math.gcd(int(sr), 16000)
        audio_np = resample_poly(audio_np, 16000 // g, int(sr) // g).astype(np.float32)

    try:
        result = model.transcribe(audio_np, language=language, fp16=(DEVICE == "cuda"))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro na transcrição: {e}")

    elapsed_ms = round((time.time() - t_start) * 1000)
    text = result.get("text", "").strip()

    print(f"[transcribe] lang={language} | {len(audio_np)/16000:.1f}s áudio | {elapsed_ms}ms | '{text[:80]}'")

    return {
        "text": text,
        "language": result.get("language", language),
        "elapsed_ms": elapsed_ms,
    }


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8765"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, log_level="info")
