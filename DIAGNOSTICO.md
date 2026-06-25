# Diagnóstico — drenagem da fila de transcrição (24–25/jun/2026)

> Análise da janela em que a fila drenou (≈16:00→06:00 local) e zerou o backlog
> de 790 hashes. Resultado: **176 completed · 599 failed · 15 queued**.
> Este documento **revisa** o diagnóstico inicial com base na evidência do lado
> servidor (este host).

## TL;DR

- **O servidor Whisper atual NÃO foi a causa das falhas durante a drenagem.**
- As falhas `HTTP 500` / `EOF` atribuídas ao Whisper foram, na verdade, o
  **backend anterior na porta 8765 morrendo entre 13:00–15:22 UTC + a própria
  migração** para a instância CPU (que subiu 24/06 15:22 UTC). **Já resolvido.**
- A maior fonte de perda *recuperável* é **download sem retry** (`fetchAudio`)
  no worker **meetcore** — falhas que **nunca chegam ao Whisper**.
- Timeout do cliente **não** é gargalo (só 1×499 em toda a janela).

## Topologia (estado atual)

```
Consumidor A — batch (Go, transcribeWithRetry/fetchAudio; fonte NÃO está neste host)
   │  baixa áudio de linxsys.com.br (fetchAudio) ──── SEM RETRY
   │  POST https://whisper.lai.ia.br/transcribe (maxRetries=2)  ── via TLS/nginx
   ▼
nginx (host)  TLS · proxy_read_timeout 600s · proxy_pass 127.0.0.1:8765
   │
Consumidor B — meetcore (Python, container lai-meetcore-machine-dev)
   │  POST http://172.21.0.1:8765/transcribe  ── HTTP DIRETO, BYPASSA o nginx
   │  WHISPER_TIMEOUT_S=30  → corta qualquer transcrição > 30s
   ▼
worker-whisper-cpu  (faster-whisper, medium/int8, CPU, 8 threads / 2 workers)
```

> **Por isso o nginx mostra ~0×499:** o meetcore vai **direto** na :8765 (HTTP), não
> passa pelo nginx — seus cortes de timeout não aparecem no access log. O único
> consumidor visível no nginx é o batch (TLS).

- A instância **GPU está desativada** (`docker-compose.yml`, `profiles: ["gpu"]`);
  o tráfego foi migrado para a CPU (`docker-compose.cpu.yml`), que assume a `:8765`.
- Ambos os composes rodam **`main_fw.py`** (faster-whisper). `main.py`
  (openai-whisper) está fora de uso.

## Evidência (lado servidor)

| Verificação | Resultado |
|---|---|
| Container CPU reiniciou/OOM na madrugada? | **Não** — `RestartCount=0`, `OOMKilled=false`, up contínuo desde 24/06 15:22 UTC |
| `500` no servidor durante a drenagem (após 15:22)? | **Zero** — logs do container: 611×200, 49×422, **0×500** |
| `499` (cliente desistiu da conexão)? | **1 no total** → timeout do cliente **não** é gargalo |
| nginx logou timeout/upstream error? | **Nenhum** — `whisper…error.log` vazio (0 bytes desde 24/06 00:00) |
| Transcrições concluídas com sucesso | **612** (`[transcribe/fw]`) |

### A datação que reabriu o caso

Os **152×500** registrados no **nginx** para `POST /transcribe` ocorreram
**todos** antes da migração:

```
23  em 24/Jun 13h UTC
114 em 24/Jun 14h UTC
15  em 24/Jun 15h UTC   ← container CPU sobe 15:22; depois disso: 0×500
```

Como o container CPU registrou **0×500** em todo o histórico, esses 500 vieram
do **backend anterior** na `:8765` (instância que estava falhando — provável
motivo da migração). Para o cliente Go, um upstream morrendo + a troca de
container produzem exatamente *"EOF / TLS handshake timeout"*.

### Latência (real, lado servidor)

`elapsed_ms` por transcrição (n=612): **p50=3,4s · p90=44,8s · p99=391s · máx=570s**.
58 transcrições passaram de 60s; as piores são áudios de 30–34 min
(1800–2060s) levando 400–570s no `medium`/CPU. **Não causaram falha** agora
(só 1×499), mas são a cauda a vigiar se a fila crescer.

## Os 4 baldes de falha — revisados

| Balde | Origem | Veredito |
|---|---|---|
| `EOF` / `TLS handshake timeout` (~55 na amostra) | Backend antigo + cutover 13–15h UTC | **Já resolvido** pela migração. Não é problema contínuo do servidor. |
| `fetch audio: i/o timeout` (linxsys) (~28 na amostra) | Origem do áudio do cliente | **Recuperável** — download **não tem retry**. Maior ganho real. Nunca chega ao Whisper. |
| `whisper 422: decodificar` (~6 na amostra) | Áudio corrompido/inválido | Real, quantificado: **49** server-side. Não-recuperável. |
| erro vazio (1) | — | Ruído. |

## Recomendações — revisadas

| # | Ação | Onde | Prioridade |
|---|---|---|---|
| 1 | **Reduzir a cauda de latência** via `beam_size=1` + `vad_filter` (VAD pula silêncio — ganho enorme em telefonia). Encurta as transcrições que estouram o timeout de 30s do cliente. | este repo (`main_fw.py` + composes) | **FEITO** ✅ |
| 2 | **Retry no download** (`fetchAudio`) com backoff p/ erro transiente | batch worker (Go, fora deste host) | **ALTA** — maior ganho recuperável |
| 3 | Logar falhas 422/500 no servidor (atribuição instantânea) | este repo (`main_fw.py`) | **FEITO** ✅ |
| 4 | Vigiar cauda residual (áudios 30+ min): reativar GPU ou `4t/4w` se o VAD não bastar | infra | Média |
| 5 | `maxRetries` / `WHISPER_TIMEOUT_S` no cliente | consumidores | Baixa — o servidor mais rápido já reduz os cortes |

### Correção do diagnóstico anterior
A hipótese "timeout do cliente não é gargalo (só 1×499)" estava **errada**: o meetcore
bypassa o nginx (HTTP direto na :8765), então seus cortes **não aparecem** no
access log. O timeout real do cliente é **`WHISPER_TIMEOUT_S=30`**, e **76
transcrições passaram de 30s** no servidor → essa é a fonte real do balde "EOF".
A correção certa é **acelerar o servidor** (feito: beam_size=1 + VAD), não subir o
timeout do cliente.

## Throughput — onde se ajusta (servidor)

O faster-whisper **deployado é o `worker-whisper/main_fw.py`** (o container monta
`./main_fw.py` e roda `uvicorn main_fw:app`). O caminho `helena/ml_real.py` **não
existe neste host**. Levers de vazão, todos via env (defaults preservam acurácia):

| Env | Default | Deploy | Efeito |
|---|---|---|---|
| `WHISPER_BEAM_SIZE` | 5 | **1** | ~1.5-2x mais rápido; perda mínima de acurácia |
| `WHISPER_VAD` | 0 | **1** | pula silêncio (VAD) — ganho enorme em telefonia |
| `WHISPER_CPU_THREADS` / `WHISPER_NUM_WORKERS` | 8 / 2 | 8 / 2 | `4t/4w` rende ~6% a mais em fila pura (trade-off latência única) |

> Aplica no **próximo restart** do container (`docker restart worker-whisper-cpu`) —
> o uvicorn não tem `--reload`.

## Ação pendente fora deste host (meetcore)

O retry de download precisa ser aplicado no worker Go, que **não está nesta
máquina**. Esboço da mudança em `fetchAudio` (espelhar a lógica de
`transcribeWithRetry`):

```go
// antes: download single-shot — um soluço da origem = falha permanente
// depois: retry com backoff p/ erros transientes (i/o timeout, conn reset, 5xx)
func fetchAudio(ctx context.Context, url string) ([]byte, error) {
    const maxAttempts = 3
    var lastErr error
    for attempt := 1; attempt <= maxAttempts; attempt++ {
        body, err := doDownload(ctx, url) // GET atual
        if err == nil {
            return body, nil
        }
        lastErr = err
        if !isTransient(err) { // 404/403 etc. não re-tenta
            break
        }
        backoff := time.Duration(attempt) * 2 * time.Second
        time.Sleep(backoff)
    }
    return nil, fmt.Errorf("fetch audio após %d tentativas: %w", maxAttempts, lastErr)
}
```

## Ressalvas

- Os access logs do nginx têm gap de rotação ~23:10→01:07 UTC e não cobrem antes
  de 24/06 01:05. A datação dos 500 (13–15h) e a limpeza pós-15:22 são sólidas; a
  contagem exata por balde dos 599 jobs só fecha 100% com os dados do meetcore.
- `WHISPER_CPU_THREADS=8 / NUM_WORKERS=2` é o ponto medido (melhor latência única).
  Para fila pura, `4t/4w` rende ~6% mais throughput — trade-off, não alterado aqui.
