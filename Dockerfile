# worker-whisper - Transcrição via Whisper + GPU
# Base com PyTorch e CUDA (funciona em CPU se GPU não disponível)
FROM pytorch/pytorch:2.7.0-cuda12.8-cudnn9-runtime

WORKDIR /app

# Dependências do sistema (soundfile, ffmpeg para Whisper)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libsndfile1 \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Dependências Python (torch já vem na base)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py .

# Cache do modelo Whisper (evita re-download a cada restart)
ENV XDG_CACHE_HOME=/app/.cache
RUN mkdir -p /app/.cache

EXPOSE 8765

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8765"]
