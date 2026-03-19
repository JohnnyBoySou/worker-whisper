# worker-whisper

Serviço local de transcrição Whisper via GPU.
Expõe `POST /transcribe` para ser chamado pelo `machine` no Railway.

## Setup

```bash
# 1. Instalar dependências (recomendado: Python 3.10+)
pip install -r requirements.txt

# 2. Configurar variáveis de ambiente
cp .env.example .env
# edite .env com seu BEARER_TOKEN e modelo desejado

# 3. Rodar
python main.py
# ou diretamente:
uvicorn main:app --host 0.0.0.0 --port 8765
```

## Variáveis de ambiente

| Variável        | Padrão  | Descrição                                      |
|-----------------|---------|------------------------------------------------|
| `WHISPER_MODEL` | `large` | Modelo: `tiny`, `base`, `small`, `medium`, `large` |
| `WHISPER_DEVICE`| `cuda`  | Device: `cuda` ou `cpu`                        |
| `API_KEY`       | *(vazio)* | Chave de autenticação (obrigatório em produção) |
| `PORT`          | `8765`  | Porta do serviço                               |

## Endpoint

### `POST /transcribe`

| Campo      | Tipo       | Descrição                        |
|------------|------------|----------------------------------|
| `audio`    | file       | Arquivo de áudio (WAV, MP3, OGG…)|
| `language` | form field | Código do idioma (padrão: `pt`)  |

**Resposta:**
```json
{
  "text": "transcrição aqui",
  "language": "pt",
  "elapsed_ms": 320
}
```

**Header obrigatório (se API_KEY configurado):**
```
X-API-Key: <sua-chave>
```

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
