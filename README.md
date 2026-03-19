# worker-whisper

Serviço de transcrição de áudio usando [OpenAI Whisper](https://github.com/openai/whisper) com aceleração GPU (CUDA).
Expõe uma API REST via FastAPI para ser consumida pelo `machine` no Railway ou qualquer outro cliente.

## Requisitos

- Python 3.10+
- NVIDIA GPU com drivers CUDA instalados (ou CPU como fallback)
- Docker + NVIDIA Container Toolkit (para rodar via container)
- ffmpeg (instalado automaticamente no Docker)

## Setup

### Com Docker (recomendado)

```bash
# 1. Criar arquivo de ambiente
cp .env.example .env
# edite .env com suas configurações

# 2. Subir o serviço
docker compose up -d

# Verificar se está rodando
docker compose logs -f lai-worker-whisper
```

O modelo Whisper é baixado na primeira execução e fica cacheado no volume `whisper-cache`.

### Sem Docker

```bash
# 1. Instalar dependências
pip install -r requirements.txt

# 2. Configurar variáveis de ambiente
cp .env.example .env
# edite .env

# 3. Rodar
python main.py
# ou:
uvicorn main:app --host 0.0.0.0 --port 8765
```

## Variáveis de ambiente

| Variável         | Padrão    | Descrição                                          |
|------------------|-----------|----------------------------------------------------|
| `WHISPER_MODEL`  | `large`   | Modelo: `tiny`, `base`, `small`, `medium`, `large` |
| `WHISPER_DEVICE` | `cuda`    | Device: `cuda` ou `cpu`                            |
| `API_KEY`        | *(vazio)* | Chave de autenticação (obrigatório em produção)    |
| `PORT`           | `8765`    | Porta do serviço                                   |

### Comparação de modelos

| Modelo   | VRAM   | Velocidade relativa | Qualidade |
|----------|--------|---------------------|-----------|
| `tiny`   | ~1 GB  | ~32x                | Baixa     |
| `base`   | ~1 GB  | ~16x                | Razoável  |
| `small`  | ~2 GB  | ~6x                 | Boa       |
| `medium` | ~5 GB  | ~2x                 | Muito boa |
| `large`  | ~10 GB | 1x                  | Melhor    |

## API

A documentação interativa (Swagger UI) fica disponível em `http://localhost:8765/docs` quando o serviço está rodando.

### `GET /health`

Verifica se o serviço está ativo e qual modelo está carregado.

```bash
curl http://localhost:8765/health
```

```json
{
  "status": "ok",
  "model": "large",
  "device": "cuda"
}
```

### `POST /transcribe`

Recebe um arquivo de áudio e retorna a transcrição.

**Parâmetros (multipart/form-data):**

| Campo      | Tipo   | Obrigatório | Descrição                              |
|------------|--------|-------------|----------------------------------------|
| `audio`    | file   | Sim         | Arquivo de áudio (WAV, MP3, OGG, FLAC) |
| `language` | string | Não         | Código do idioma (padrão: `pt`)        |

**Header de autenticação (se `API_KEY` estiver configurado):**

```
X-API-Key: <sua-chave>
```

**Exemplos:**

```bash
# Transcrição básica (português)
curl -X POST http://localhost:8765/transcribe \
  -H "X-API-Key: sua-chave" \
  -F "audio=@gravacao.wav"

# Especificando idioma
curl -X POST http://localhost:8765/transcribe \
  -H "X-API-Key: sua-chave" \
  -F "audio=@recording.mp3" \
  -F "language=en"
```

**Resposta (200):**

```json
{
  "text": "transcrição do áudio aqui",
  "language": "pt",
  "elapsed_ms": 320
}
```

**Erros:**

| Status | Descrição                                    |
|--------|----------------------------------------------|
| 401    | `API_KEY` configurado e header ausente/errado |
| 422    | Arquivo de áudio inválido ou corrompido      |
| 500    | Erro interno na transcrição                  |

## Integração com machine (Railway)

No Railway, adicione as env vars:

```
WHISPER_SERVICE_URL=https://whisper.lai.ia.br
WHISPER_API_KEY=<mesma chave configurada aqui>
```

O `machine` usará essas vars automaticamente ao invés de rodar Whisper localmente.

## Expor para a internet (sem domínio próprio)

```bash
# Cloudflare Tunnel (recomendado — permanente e gratuito)
cloudflared tunnel --url http://localhost:8765

# ou ngrok (temporário)
ngrok http 8765
```

## Troubleshooting

| Problema | Solução |
|----------|---------|
| `CUDA out of memory` | Use um modelo menor (`WHISPER_MODEL=small`) ou libere VRAM |
| `Could not load library libcudnn` | Instale NVIDIA Container Toolkit: `apt install nvidia-container-toolkit` |
| Modelo demora para iniciar | Normal na primeira execução — o download do modelo `large` tem ~3 GB |
| Áudio não é reconhecido | Verifique se o formato é suportado (WAV, MP3, OGG, FLAC). Precisa do ffmpeg instalado |
| `401 Unauthorized` | Envie o header `X-API-Key` com o valor correto |
