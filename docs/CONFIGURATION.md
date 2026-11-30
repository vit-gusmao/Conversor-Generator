# Referência de configuração

Esta página lista cada variável de ambiente que o código realmente lê, para a versão 100% local do Conversor Generator. Os padrões, os arquivos que cada componente lê e o status de cada variável foram conferidos no código-fonte em 2026-11-18.

Para o fluxo de uma conversão, veja [FLOW](FLOW.md). Para armazenamento e retenção, veja [STORAGE](STORAGE.md). Para operação no dia a dia, veja [OPERATIONS](OPERATIONS.md).

## Índice

1. [Como a configuração é carregada](#como-a-configuração-é-carregada)
2. [Legenda de status](#legenda-de-status)
3. [Motor de conversão (converter)](#motor-de-conversão-converter)
4. [API pública (NestJS)](#api-pública-nestjs)
5. [Interface web (Vite)](#interface-web-vite)
6. [Adaptador MCP](#adaptador-mcp)
7. [Docker Compose](#docker-compose)
8. [Segredos locais](#segredos-locais)
9. [Opções por conversão](#opções-por-conversão)
10. [Receitas](#receitas)
11. [Pontos de atenção](#pontos-de-atenção)

---

## Como a configuração é carregada

A precedência geral, do mais forte para o mais fraco, é:

1. Variável de ambiente real do processo (`$env:NOME="valor"` no PowerShell, `set NOME=valor` no cmd).
2. Arquivo `.env` lido pelo componente.
3. Padrão definido no código.

Cada componente lê arquivos diferentes. Esta é a parte que mais causa confusão.

### Motor de conversão (Python)

`services/converter/config.py` usa `pydantic-settings`. Ele lê, nesta ordem:

1. `<raiz>/.env`
2. `services/converter/.env`

O último arquivo encontrado vence, então `services/converter/.env` sobrepõe o da raiz. Se nenhum existir, o motor procura `.env` no diretório de execução. Os nomes não diferenciam maiúsculas e minúsculas.

Os valores vão para o objeto `Settings`. Eles **não** são copiados para `os.environ`. Por isso, três variáveis lidas com `os.getenv` ou `os.environ` precisam ser variáveis de ambiente reais do processo, e não entradas de `.env`:

| Variável | Onde é lida | Como definir |
|---|---|---|
| `CONVERTER_OCR_ENGINE` | `engine/ocr/engines.py` | variável de processo |
| `TESSERACT_CMD` | `engine/ocr/engines.py` | variável de processo |
| `LOG_JSON` | `logging_setup.py` | variável de processo |

No PowerShell: `$env:LOG_JSON="1"`. No cmd: `set LOG_JSON=1`. Só vale para a janela onde o comando foi executado.

`LOG_LEVEL` funciona no `.env`, porque o `Settings` é que é passado para `configure_logging`.

### API pública (NestJS)

`apps/api/src/config/app-config.module.ts` usa `@nestjs/config` com `envFilePath: ['../../.env', '.env']`. Esses caminhos são **relativos ao diretório de execução**. Quando a API roda por `npm --prefix apps/api run start:dev`, o diretório é `apps/api`, e os caminhos funcionam. Se você executar `node apps/api/dist/main.js` a partir da raiz, `../../.env` aponta para fora do repositório e o `.env` da raiz não é encontrado.

Quando o mesmo nome aparece nos dois arquivos, o **primeiro** encontrado vence: o da raiz tem precedência sobre `apps/api/.env`.

### Interface web (Vite)

`apps/web/vite.config.ts` chama `loadEnv(mode, process.cwd(), '')`. Com o Vite rodando em `apps/web`, ele lê **`apps/web/.env*`**, e **não** o `.env` da raiz. Portanto `VITE_API_BASE` e `VITE_API_PROXY_TARGET` precisam estar em `apps/web/.env` (ou no ambiente do shell) para terem efeito.

As variáveis `VITE_*` são embutidas no bundle no momento do build. Mudar `VITE_API_BASE` exige um novo `npm run build`.

### Adaptador MCP

`apps/mcp` não usa nenhuma biblioteca de `.env`. Ele lê apenas `process.env`. Defina as variáveis no ambiente do processo ou no bloco `env` da configuração do host MCP (Claude Desktop, Cursor etc.).

### Exemplos de `.env`

**Standalone, uso local.** Não é preciso nenhum `.env`: todos os padrões funcionam. Se quiser ajustar algo, crie `<raiz>/.env` com:

```
RUNTIME_MODE=standalone
CONVERTER_OCR_ENABLED=true
CONVERTER_INTERNAL_TOKEN=troque-por-um-valor-longo
JWT_SECRET=troque-por-outro-valor-longo
```

**Modo full, uso local.** Um único `<raiz>/.env` serve à API NestJS e ao motor, então `JWT_SECRET` e `CONVERTER_INTERNAL_TOKEN` ficam iguais automaticamente:

```
RUNTIME_MODE=full
API_PORT=3000
API_HOST=127.0.0.1
CONVERTER_INTERNAL_URL=http://localhost:8000
CONVERTER_INTERNAL_TOKEN=<valor gerado, ver Segredos locais>
JWT_SECRET=<valor gerado, ver Segredos locais>
ALLOWED_ORIGINS=http://localhost:5173,http://localhost:3000
PUBLIC_API_URL=http://localhost:3000
```

O `PDF2X_API_BASE_URL` do MCP **não** vai nesse arquivo, porque o MCP não lê `.env`. Veja [Adaptador MCP](#adaptador-mcp).

---

## Legenda de status

| Status | Significado |
|---|---|
| **ativo** | Lida e usada no comportamento. |
| **só informativo** | Lida, mas só aparece em respostas de configuração ou status. Nenhuma decisão de execução depende dela. |
| **lido mas sem efeito** | Declarada e parseada, mas nenhum código a consome. |
| **anunciado mas não aplicado** | Aparece em respostas de capacidade ou configuração para a interface, mas nenhum código recusa ou limita nada com ela. |
| **obsoleto** | Mantida só por compatibilidade. O padrão do produto não a aplica. |

---

## Motor de conversão (converter)

Caminhos relativos a `services/converter/`. Os nomes de variável são os aliases do `Settings`.

### Runtime

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `RUNTIME_MODE` | `standalone` | `config.py`; `api/main.py`; `automation/executor.py`; `api/capabilities.py` | ativo | Declara o modo do motor: `standalone` ou `full`. Outro valor impede a inicialização. | No `standalone`, `AUTOMATION_EXECUTOR_ENABLED=true` liga o calendário no processo (`api/main.py`). No `full`, o executor só roda pelo processo `python -m automation.cli`. Também é reportado em `/capabilities`. O padrão do NestJS é `full`. |
| `LOG_LEVEL` | `INFO` | `config.py`; `api/main.py`; `worker/cli.py` (via `configure_logging`) | ativo | Nível do log: `DEBUG`, `INFO`, `WARNING`, `ERROR`. Valor inválido cai para `INFO`. | Funciona no `.env`. |
| `LOG_JSON` | vazio (texto) | `logging_setup.py` (`os.getenv`) | ativo, só variável de processo | Logs em JSON quando `1`, `true` ou `yes`. | Não lida do `.env`. |
| `CONVERTER_PORT` | `8000` | `config.py`; `starter-local-server.cmd`; `desktop_entry.py` | ativo no starter e no entry point do desktop | Porta do motor. | O `starter-local-server.cmd` lê `CONVERTER_PORT` do ambiente do processo (não do `.env`), usa `8000` se ela não estiver definida, e passa a porta ao uvicorn com `--port`. O `desktop_entry.py` usa a mesma variável como padrão de `--port` (`0` = porta livre do SO). O uvicorn manual não lê a variável: use `--port`. |
| `WEB_ORIGIN` | `http://localhost:5173` | `config.py` | lido mas sem efeito | Origem do SPA. | Sem leitor. A origem liberada no CORS é `ALLOWED_ORIGINS`. |
| `ALLOWED_ORIGINS` | `http://localhost:5173,http://localhost:3000` | `config.py` (campo `allow_origins`); `api/main.py` (CORS) | ativo | Origens liberadas no CORS, separadas por vírgula. | Se for definida como vazia, o CORS passa a aceitar `*`. Não deixe vazia. |

### Armazenamento

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `CONVERTER_DATABASE_URL` | `sqlite:///./data/converter.db` | `config.py`; `models/db.py`; `migrations/env.py` | ativo | Banco do motor. Aceita SQLite ou `postgresql+psycopg://...`. | O caminho SQLite é relativo a `services/converter/`, não ao diretório de execução. |
| `STORAGE_BACKEND` | `local` | `config.py`; `storage/__init__.py`; `api/main.py` | ativo | `local` ou `s3`. Outro valor impede a inicialização. | |
| `STORAGE_LOCAL_ROOT` | `./data/storage` | `config.py` (`storage_dir`); `storage/local.py` | ativo | Pasta dos artefatos quando `STORAGE_BACKEND=local`. | Relativa a `services/converter/`. |
| `S3_ENDPOINT` | nenhum | `storage/s3.py` | ativo com `s3` | URL do S3 ou MinIO. | |
| `S3_REGION` | `us-east-1` | `storage/s3.py` | ativo com `s3` | Região do bucket. | |
| `S3_ACCESS_KEY` | nenhum | `storage/s3.py` | ativo com `s3` | Chave de acesso. | Não versionar. |
| `S3_SECRET_KEY` | nenhum | `storage/s3.py` | ativo com `s3` | Segredo de acesso. | Não versionar. |
| `S3_BUCKET` | `pdf2x` | `storage/s3.py` | ativo com `s3` | Nome do bucket. | |
| `S3_SECURE` | `false` | `storage/s3.py` | ativo com `s3` | Usa TLS quando `true`. | |

### Fila

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `CONVERTER_QUEUE` | `inline` | `jobqueue/__init__.py` | ativo | `inline` executa em threads do próprio processo. `celery` usa Celery com Redis. | Qualquer valor diferente de `celery` é tratado como `inline`. |
| `CONVERTER_WORKERS` | `2` | `jobqueue/inline.py`; `jobqueue/scheduler.py` | ativo com `inline` | Número de execuções em paralelo no modo `inline`. | No Compose o motor define `1`, e o worker Celery usa `-c 2`. |
| `CONVERTER_TASK_TIMEOUT_SECONDS` | `0` | `jobqueue/inline.py`; `worker/celery_app.py` | ativo | Prazo global por documento. `0` desativa o prazo. | Cada chamada ao MiniCPM continua limitada por `OCR_VLM_TIMEOUT_SECONDS`. |
| `REDIS_URL` | `redis://localhost:6379/0` | `jobqueue/celery_queue.py`; `worker/celery_app.py` | ativo só com `celery` | Broker e backend do Celery. | Sem efeito no modo `inline`. |

### Fontes e automação

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `SOURCE_IMPORTS_ENABLED` | `true` | `sources/importer.py`; `api/capabilities.py` | ativo | Habilita importações por caminho. Com `false`, `POST /sources/{id}/imports` responde `409 FEATURE_DISABLED`. | Histórico e definições permanecem; só o trabalho novo é recusado. |
| `SPREADSHEET_INPUT_ENABLED` | `true` | `ingestion/registry.py`; `api/capabilities.py` | ativo | Habilita admissão de XLSX/CSV. Com `false`, o arquivo não é reconhecido como planilha. | PDFs e imagens não são afetados. |
| `AUTOMATION_EXECUTOR_ENABLED` | `false` | `api/main.py` (lifespan); `api/capabilities.py`; `automation/run_service.py` | ativo | Liga o loop de calendário no processo standalone. | No modo `full` use `python -m automation.cli`; o desktop liga a flag no perfil gerenciado. O `starter-local-server.cmd` define `true` quando a variável não está definida no ambiente. |
| `AUTOMATION_POLL_SECONDS` | `5` | `automation/loop.py`; `automation/cli.py` | ativo | Intervalo de varredura do calendário. | Valores menores que 1 são elevados para 1. |
| `AUTOMATION_HISTORY_RETENTION_DAYS` | `90` | `automation/cleanup.py` | ativo | Retenção do histórico detalhado de automação. | Nunca apaga originais nem artefatos de conversão. |
| `AUTOMATION_FAILURE_RETENTION_DAYS` | `7` | `automation/cleanup.py` | ativo | Retenção de ocorrências com falha. | Limpeza roda no máximo uma vez por dia pelo loop. |
| `DESKTOP_HOST_ENABLED` | `false` | `api/capabilities.py` | anunciado | Sinaliza a capacidade de host desktop. | O desktop passa `true`; não altera rotas por si só. |
| `APP_DATA_DIR` | derivado | `config.py` (`data_dir`); `runtime/paths.py` | ativo | Diretório mutável do runtime (banco, storage, work, logs, backups, identidade). | Obrigatório no pacote; o desktop aponta para o `userData` |
| `WORK_DIR` | `APP_DATA_DIR/work` | `worker/tasks.py`; `runtime/paths.py` | ativo | Temporários e snapshots controlados. | Fora de `Program Files`/ASAR |
| `LOG_DIR` | `APP_DATA_DIR/logs` | `runtime/paths.py` | ativo | Logs rotativos do runtime empacotado. | |
| `WEB_DIST_DIR` | `apps/web/dist` | `api/main.py` | ativo | SPA servida pelo backend empacotado. | Recurso somente leitura |

### Limites

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `CONVERTER_MAX_PAGES` | nenhum | `config.py` (`max_pages()`) | obsoleto | Teto de páginas legado. | Sem efeito enquanto `LARGE_DOCUMENT_PIPELINE_ENABLED=true`, que é o padrão. Mesmo com a flag em `false`, o motor não recusa nem trunca: o inspetor só registra um aviso (`engine/inspector/pdf_inspector.py`). |
| `CONVERTER_MAX_PDF_BYTES` | `52428800` (50 MiB) | `config.py` (`max_bytes()`); `api/service.py`; `engine/inspector/pdf_inspector.py`; `api/public_routes.py` | ativo | Tamanho máximo de um PDF. | O limite efetivo é o menor entre este valor e `UPLOAD_MAX_BYTES`. |
| `CONVERTER_MAX_IMAGE_FRAMES` | `500` | `ingestion/image_input.py`; `api/capabilities.py` | ativo | Guarda de recurso: quadros máximos de uma imagem multiquadro (TIFF, GIF). | Não é teto de páginas de PDF. |
| `CONVERTER_MAX_IMAGE_MEGAPIXELS` | `40.0` | `ingestion/image_input.py`; `api/capabilities.py` | ativo | Megapixels máximos por imagem. | Guarda de recurso. |
| `CONVERTER_MAX_JOB_MEGAPIXELS` | `200.0` | `ingestion/image_input.py`; `api/capabilities.py` | ativo | Megapixels somados de um trabalho. | Guarda de recurso. |
| `UPLOAD_MAX_BYTES` | `52428800` (50 MiB) | `config.py` (`max_bytes()`); `api/service.py` (`POST /conversions`) | ativo | Limite do envio simples de arquivo único no motor. O efetivo é o menor entre este valor e `CONVERTER_MAX_PDF_BYTES` (`FILE_TOO_LARGE`, HTTP 400). | Lotes e envio por partes **não** têm teto de tamanho de documento no motor (`api/batch_service.py`). No NestJS, o mesmo nome limita o corpo da requisição e o envio legado de arquivo único; o teto por item de lote é `UPLOAD_MAX_FILE_BYTES`, sem teto por padrão. Veja [API pública](#api-pública-nestjs). |
| `UPLOAD_MAX_PAGES` | nenhum | `config.py` (`max_pages()`) | obsoleto | Teto de páginas legado no motor. | Mesma regra de `CONVERTER_MAX_PAGES`. No NestJS, a regra é outra: ver [API pública](#api-pública-nestjs). |
| `CONVERTER_TARGET_FORMATS` | `xlsx,txt,csv,fields_xlsx,fields_csv` | `config.py` (`target_formats()`); `worker/tasks.py`; `api/service.py` | ativo | Formatos gerados quando a conversão não pede nenhum. | Formatos válidos: XLSX completo, TXT, CSV de tabelas, planilha de campos e CSV de campos. Imagens geram só TXT. |

### PDFs grandes e lotes

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `LARGE_DOCUMENT_PIPELINE_ENABLED` | `true` | `config.py` (`max_pages()`); `api/public_routes.py` | ativo | Chave do processamento integral do documento. Com `true`, nenhum teto de páginas é aplicado. | No NestJS é só informativa. |
| `BATCH_UPLOAD_ENABLED` | `true` | `api/batch_service.py`; `api/capabilities.py`; `api/public_routes.py` | ativo | Liga lotes e envio em partes no motor. | No NestJS, `false` também recusa novos lotes (`batches.service.ts`). |
| `MAX_FILES_PER_BATCH` | nenhum | `api/capabilities.py`; `api/public_routes.py` | anunciado mas não aplicado | Quantidade máxima de arquivos por lote. | Nada recusa um lote pelo número de arquivos. |
| `UPLOAD_PART_BYTES` | `8388608` (8 MiB) | `config.py`; `api/upload_service.py`; `api/batch_service.py`; `api/capabilities.py` | ativo | Tamanho de cada parte no envio em partes. | É parâmetro de transporte, não limite de documento. Use o mesmo valor no motor e no NestJS. |
| `UPLOAD_SESSION_TTL_HOURS` | `24` | `api/upload_service.py`; `api/batch_service.py` | ativo | Validade de uma sessão de envio que não foi concluída. | |
| `UPLOAD_CONCURRENCY` | `3` | `config.py` (campo `upload_concurrency`) | lido mas sem efeito | Paralelismo de envio. | Nenhum leitor no motor. A web usa 3 fixo (`MAX_PARALLEL_TRANSFERS`). |
| `CHECKPOINT_REUSE_ENABLED` | `true` | `engine/pipeline.py` | ativo | Reaproveita os checkpoints por página quando a mesma execução é retomada. | |
| `CONVERTER_PAGE_WINDOW` | `25` | `config.py` | lido mas sem efeito | Janela de páginas por checkpoint. | Sem leitor. |

### OCR híbrido (MiniCPM-OCR + PP-DocLayoutV3)

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `CONVERTER_RENDER_DPI` | `300` | `engine/ocr/ocr_runner.py`; `engine/ocr/rasterize.py`; `worker/tasks.py` | ativo | DPI usado para rasterizar páginas antes do OCR. | No caminho de OCR observado, o `ocr.dpi` de cada conversão não é passado: vale este valor. Veja [Opções por conversão](#opções-por-conversão). |
| `CONVERTER_OCR_ENABLED` | `true` | `config.py`; `api/service.py`; `worker/tasks.py`; `api/internal_routes.py` | ativo | Padrão de `ocr.enabled`. | PDFs não podem desligar o OCR; `false` falha com `HYBRID_REQUIRED`. |
| `CONVERTER_OCR_MIN_CONFIDENCE` | `0.45` | `engine/ocr/ocr_runner.py` | ativo | Confiança mínima de uma palavra reconhecida. | |
| `CONVERTER_OCR_MAX_PIXELS` | `40000000` | `engine/ocr/rasterize.py` | ativo | Teto de pixels de uma página rasterizada. Acima disso, a escala é reduzida. | |
| `CONVERTER_MAX_FALLBACK_ATTEMPTS` | `2` | `engine/ocr/ocr_runner.py` | ativo | Tentativas extras com imagem melhorada quando o OCR falha. | Total de tentativas = valor + 1. |
| `CONVERTER_OCR_ENGINE` | vazio | `engine/ocr/engines.py` (`os.getenv`) | ativo em caminhos internos/legados | Preferência de motor para rotas de OCR não híbridas. | Não altera o OCR híbrido obrigatório das conversões PDF. |
| `OCR_VLM_ENABLED` | `true` | `engine/pipeline.py` | ativo | Deve permanecer ligado para conversões PDF. | Se desligado, a conversão falha com `HYBRID_REQUIRED`; não há degradação para somente texto nativo. |
| `OCR_VLM_HOST` | `127.0.0.1` | `engine/pipeline.py` + `engine/ocr/minicpm.py` | ativo | Host do Ollama. | |
| `OCR_VLM_PORT` | `11434` | `engine/pipeline.py` + `engine/ocr/minicpm.py` | ativo | Porta do Ollama. | |
| `OCR_VLM_MODEL` | `openbmb/minicpm-ocr1.0:f16` | `engine/pipeline.py` + `engine/ocr/minicpm.py` | ativo | Modelo obrigatório usado pelo Ollama via `/api/chat`. | Instale com `ollama pull openbmb/minicpm-ocr1.0:f16`. |
| `OCR_VLM_TIMEOUT_SECONDS` | `300` | `engine/pipeline.py` + `engine/ocr/minicpm.py` | ativo | Timeout de cada chamada ao Ollama, em segundos. | É o timeout de OCR que de fato vale. |
| `OCR_VLM_NUM_CTX` | `8192` | `engine/pipeline.py` + `engine/ocr/minicpm.py` | ativo | Janela de contexto enviada ao modelo. | |
| `OCR_VLM_NUM_PREDICT` | `4096` | `engine/pipeline.py` + `engine/ocr/minicpm.py` | ativo | Máximo de tokens gerados por página. | |
| `OCR_VLM_KEEP_ALIVE` | `0` | `engine/pipeline.py` + `engine/ocr/minicpm.py` | fixo | Descarrega o modelo imediatamente após cada resposta de OCR. | Valores diferentes de `0` são rejeitados na inicialização; o payload de cada chamada envia esse valor explicitamente. |
| `OCR_VLM_NUM_GPU` | vazio (automático) | `engine/pipeline.py` + `engine/ocr/minicpm.py` | ativo | Número de camadas na GPU. Vazio deixa o Ollama decidir. | Verifique com `ollama ps`. |
| `LAYOUT_MODEL_DIR` | `{data_dir}/models/layout/pp-doclayoutv3` | `config.py`; `engine/hybrid/layout_detector.py` | ativo | Diretório do PP-DocLayoutV3. | Instale os arquivos preparados com `pdf2x models install-layout --from-dir <pasta>`. |
| `LAYOUT_BACKEND` | `auto` | `config.py`; `engine/hybrid/layout_detector.py` | ativo | `auto`, `onnx` ou `transformers`. | `auto` tenta ONNX Runtime e depois Transformers; o fallback requer `pip install -e ".[layout-dev]"` (inclui torchvision) e pode rodar em CPU. `fake` é reservado a testes internos. |
| `HYBRID_STRICT` | `true` | `config.py`; `engine/pipeline.py` | obrigatório | Mantém preflight estrito de PyMuPDF, layout, Ollama e MiniCPM. | Valor `false` é rejeitado na inicialização. |
| `OCR_VLM_MAX_CONCURRENT` | `1` | `llm/coordinator.py` | ativo | Limita chamadas OCR simultâneas. | O coordenador serializa OCR e assistente dentro do mesmo processo; em implantações com processos distintos, `OLLAMA_MAX_LOADED_MODELS=1` deve ser configurado no servidor Ollama. |

### Assistente

O assistente é opcional e vem habilitado por padrão. Conversões não dependem dele.

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `ASSISTANT_ENABLED` | `true` | `assistant/service.py`; `api/capabilities.py` | ativo | Liga o assistente. | Precisa do Ollama com o Qwen3.5 9B instalado. |
| `ASSISTANT_PROVIDER` | `ollama` | `assistant/service.py` | só informativo | Nome do provedor. | Só o Ollama existe. Não há ramificação por este valor. |
| `ASSISTANT_HOST` | `127.0.0.1` | `assistant/ollama_client.py`; `assistant/service.py` | ativo | Host do Ollama para o assistente. | Também define se a instância é reportada como local. |
| `ASSISTANT_PORT` | `11434` | `assistant/ollama_client.py` | ativo | Porta do Ollama para o assistente. | |
| `ASSISTANT_MODEL` | `qwen3.5:9b-q4_K_M` | `assistant/ollama_client.py`; `assistant/service.py` | ativo | Modelo de chat. | Modelos legados `qwen3.5:4b` e `nomic-embed-text` são rejeitados. Instale com `ollama pull qwen3.5:9b-q4_K_M`. |
| `ASSISTANT_CONTEXT_TOKENS` | `4096` | `assistant/ollama_client.py`; `assistant/context_budget.py` | ativo | Janela de contexto do chat (`num_ctx`). | Padrão alinhado ao tier Ollama abaixo de 24 GiB VRAM; aumente explicitamente se o host tiver memória suficiente. O orçamento reserva a saída e limita o histórico. |
| `ASSISTANT_MAX_OUTPUT_TOKENS` | `2048` | `assistant/ollama_client.py`; `assistant/context_budget.py` | ativo | Máximo de tokens na resposta (`num_predict`). | |
| `ASSISTANT_TEMPERATURE` | `0.2` | `assistant/ollama_client.py` | ativo | Temperatura da geração. | |
| `ASSISTANT_KEEP_ALIVE` | `0` | `assistant/ollama_client.py` | fixo | Descarrega o modelo imediatamente após cada resposta de chat/mapa. | Valores diferentes de `0` são rejeitados na inicialização; `keep_alive` por chamada prevalece sobre o padrão do servidor Ollama. |
| `ASSISTANT_TIMEOUT_SECONDS` | `120` | `assistant/ollama_client.py` | ativo | Timeout de uma resposta. | |
| `ASSISTANT_MAX_CONCURRENT` | `1` | `api/knowledge_routes.py`; `llm/coordinator.py` | ativo | Limite de respostas simultâneas do chat. | O endpoint aplica o semáforo; o coordenador serializa OCR e chat dentro do mesmo processo. Configure `OLLAMA_MAX_LOADED_MODELS=1` no processo Ollama para impor o teto de modelos residentes entre processos. |
| `ASSISTANT_THINKING` | `false` | `assistant/ollama_client.py` | ativo | Ativa o fluxo de raciocínio do Qwen3.5. | Deixar desligado evita que a resposta fique sem tokens. |
| `ASSISTANT_REQUIRE_SOURCES` | `true` | `assistant/service.py` | ativo | Exige citações de fonte nas respostas. | Sem citações, o assistente devolve um aviso de evidência insuficiente, em vez de uma resposta. |
| `ASSISTANT_SEND_IMAGES` | `true` | `assistant/service.py` | ativo | Envia imagens anexadas à mensagem original para o modelo de visão. | Máximo de quatro originais por mensagem; lado máximo de 1536 px. O texto extraído continua disponível quando desligado. |

### Segurança

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `CONVERTER_INTERNAL_TOKEN` | `dev-internal-token-change-me` | `api/deps.py` (`internal_guard`); `worker/tasks.py` | ativo | Token entre a API NestJS e o motor, enviado no cabeçalho `x-internal-token`. | Deve ser idêntico nos dois serviços. Se ficar no padrão, o motor avisa no início. Veja [Segredos locais](#segredos-locais). |
| `JWT_SECRET` | `dev-jwt-secret-change-me` | `api/deps.py` | ativo | Chave que assina e valida os tokens locais (HS256). | Se ficar no padrão, o motor avisa no início. |
| `JWT_EXPIRES_IN_SECONDS` | `604800` (7 dias) | `api/deps.py`; `api/public_routes.py` | ativo | Validade do token local, em segundos. | Não confundir com `JWT_EXPIRES_IN=7d` do NestJS. |
| `AUTH_MODE` | `optional` | `api/deps.py`; `api/public_routes.py` | ativo | `optional` ou `required`. | Não há validação do valor. Só `required` é checado explicitamente; qualquer outro valor se comporta como `optional`. |

### Desktop e inicializador Windows

Variáveis usadas pelo aplicativo Windows (`apps/desktop`, que as passa ao backend) e pelo `starter-local-server.cmd`. Não são necessárias no uso standalone comum.

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `APP_DATA_DIR` | nenhum | `config.py`; `runtime/paths.py` | ativo | Raiz de todo estado mutável do pacote (banco, storage, work, logs, backups, identidade). | Definida pelo supervisor Electron com o `userData`. |
| `DESKTOP_BOOTSTRAP_SECRET` | nenhum | `config.py`; `api/main.py`; `api/desktop_guard.py` | ativo com `DESKTOP_HOST_ENABLED=true` | Segredo por início que o host envia em `x-desktop-host`. | Gerado pelo supervisor a cada spawn; nunca gravado em `.env` nem exposto à página. |
| `DESKTOP_HOST_ENABLED` | `false` | `config.py`; `api/main.py`; `api/capabilities.py` | ativo | Liga o guard HTTP do host: exige `x-desktop-host`, `Host` em loopback e `Origin` igual à própria origem. Único caminho sem guard: `GET /health`. | O `desktop_entry.py` força `true`. |
| `CONVERTER_HOST` | `127.0.0.1` | `desktop_entry.py` | ativo no entry point do desktop | Interface de bind do backend empacotado. | |
| `CONVERTER_READINESS_FILE` | nenhum | `desktop_entry.py` (`--readiness-file`) | ativo | Arquivo em que o backend publica `{port, boot_id, version}`. | Gravado de forma atômica (arquivo temporário e renomeação). |
| `WORK_DIR`, `LOG_DIR`, `WEB_DIST_DIR` | derivados de `APP_DATA_DIR` (`work/`, `logs/`) | `runtime/paths.py` | ativo | Pastas de trabalho e de logs do runtime; `WEB_DIST_DIR` aponta para a SPA do pacote. | Quando ausentes, valem os derivados. Os caminhos são aplicados ao ambiente do processo na inicialização. |
| `CG_VENV_DIR` | `services\converter\.venv` | `starter-local-server.cmd` | ativo no starter | Venv explícito escolhido pelo operador. | Lida do ambiente do processo. Um diretório inexistente pode ser criado; um existente inválido/desatualizado é preservado e causa erro. Sem override, um venv compartilhado inválido/desatualizado usa fallback isolado em `services\converter\.venv-launcher-<hash-do-pyproject>`. |
| `CG_NOPAUSE` | nenhum | `starter-local-server.cmd` | ativo no starter | Com `1`, não aguarda tecla em caso de erro. | Uso automatizado. |

Detalhes de operação do aplicativo estão em [DESKTOP](DESKTOP.md).

### Retenção

A retenção está **anunciada, mas não aplicada**. Nenhum job apaga arquivos por prazo. Os valores aparecem em `/settings` e são gravados como metadado nos artefatos.

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `RETENTION_PDF_DAYS` | `7` | `api/public_routes.py` | anunciado mas não aplicado | Prazo anunciado para o PDF original. | Nenhum código apaga o PDF pelo prazo. |
| `RETENTION_XLSX_DAYS` | `30` | `repositories/conversion_repository.py` (gravado como `retention_days` no artefato); `api/public_routes.py` | anunciado mas não aplicado | Prazo anunciado para o XLSX e o texto. | Registrado no metadado, mas nenhum expurgo lê esse campo. |
| `RETENTION_AUDIT_DAYS` | `90` | `repositories/conversion_repository.py`; `api/public_routes.py` | anunciado mas não aplicado | Prazo anunciado para a trilha de auditoria. | Mesmo caso de `RETENTION_XLSX_DAYS`. |
| `ARTIFACT_COMPRESSION` | `true` | nenhum | lido mas sem efeito | Compressão de artefatos. | Sem leitor. |

### Integração

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `CONVERTER_PUBLIC_URL` | `http://localhost:8000` | `automation/executor.py` | ativo no modo `full` | Endereço do gateway NestJS que o executor de automação usa para enviar efeitos. | No compose, o serviço `automation` define `http://api:3000`. Sem efeito no modo `standalone`. |
| `PUBLIC_API_URL` | `http://localhost:3000` | nenhum | lido mas sem efeito | URL pública da API. | Sem leitor no motor. No NestJS também não há consumidor. |
| `CONVERTER_CALLBACK_URL` | vazio | `worker/tasks.py` (`_notify_node`) | ativo quando definida | Endereço que recebe o andamento da conversão. No Compose: `http://api:3000/api/v1/internal/hooks/converter`. | Sem ela, o motor não envia essas notificações. |

---

## API pública (NestJS)

Caminho de origem: `apps/api/src/config/configuration.ts`. Os padrões abaixo são os do código.

### Runtime e API

| Variável | Padrão | Status | O que faz | Observações |
|---|---|---|---|---|
| `RUNTIME_MODE` | `full` | só informativo | Modo declarado. | Padrão **diferente** do motor, que é `standalone`. |
| `ENGINE_VERSION` | `1.0.0` | só informativo | Versão reportada em `/settings`. | |
| `LOG_LEVEL` | `info` | só informativo | Nível de log declarado. | Nenhum logger do NestJS lê este valor. Aceita `debug`, `info`, `warn`, `error`. |
| `API_PORT` | `3000` | ativo | Porta da API. | |
| `API_HOST` | `127.0.0.1` | ativo | Interface onde a API escuta. | No Docker a imagem define `0.0.0.0`. Mantenha `127.0.0.1` no uso local. |
| `API_DATABASE_URL` | `file:./data/api.db` | ativo | Banco da API, lido pelo Prisma no `schema.prisma`. | Caminho SQLite resolvido pelo Prisma em relação ao schema (`apps/api/prisma/`). |
| `JWT_SECRET` | `dev-only-insecure-secret-change-me` | ativo | Chave que assina os tokens da API. | Padrão diferente do motor. Veja [Segredos locais](#segredos-locais). |
| `JWT_EXPIRES_IN` | `7d` | ativo | Validade do token da API (aceita sufixos de tempo). | Nome e unidade diferentes de `JWT_EXPIRES_IN_SECONDS` do motor. |
| `AUTH_MODE` | `optional` | ativo | `optional` ou `required`. Valores inválidos caem para `optional`. | |
| `UPLOAD_MAX_BYTES` | `52428800` | ativo | Limite do corpo de requisição e do endpoint legado de arquivo único. | |
| `UPLOAD_MAX_PAGES` | nenhum | obsoleto | Teto de páginas do endpoint legado. | Se definida, `FileValidationService` recusa PDFs acima dela com `TOO_MANY_PAGES`. Sem ela, não há teto. |
| `ALLOWED_ORIGINS` | `http://localhost:5173,http://localhost:3000` | ativo | Origens liberadas no CORS. | |
| `PUBLIC_API_URL` | `http://localhost:3000` | lido mas sem efeito | URL pública da API. | Sem consumidor. |

### Upload e lotes

| Variável | Padrão | Status | O que faz | Observações |
|---|---|---|---|---|
| `UPLOAD_PART_BYTES` | `8388608` | ativo | Tamanho da parte no envio em partes (mínimo 64 KiB). | Usado em `batches.service.ts`. |
| `UPLOAD_PART_MAX_BYTES` | `33554432` | anunciado mas não aplicado | Maior parte aceita, anunciada em `/settings`. | Nenhum código recusa parte acima dele. Nunca fica abaixo de `UPLOAD_PART_BYTES`. |
| `UPLOAD_CONCURRENCY` | `3` | lido mas sem efeito | Paralelismo de envio. | Lida, mas nem anunciada. A web usa 3 fixo. |
| `MAX_FILES_PER_BATCH` | nenhum | anunciado mas não aplicado | Máximo de arquivos por lote. | Anunciado em `/settings`. Nada recusa um lote pelo número de arquivos. |
| `UPLOAD_MAX_FILE_BYTES` | nenhum (sem teto) | ativo quando definida | Tamanho máximo de um arquivo do lote. | Aplicada em `batches.service.ts`, com `FILE_TOO_LARGE`. Consta comentada no `.env.example`. |
| `UPLOAD_SESSION_TTL_HOURS` | `24` | ativo | Validade de uma sessão incompleta. | |
| `UPLOAD_MAX_DOCUMENT_BYTES` | nenhum | lido mas sem efeito | Teto de bytes por documento. | Sem consumidor. |

### Funcionalidades

| Variável | Padrão | Status | O que faz | Observações |
|---|---|---|---|---|
| `BATCH_UPLOAD_ENABLED` | `true` | ativo | Liga lotes. | `false` recusa novos lotes. |
| `LARGE_DOCUMENT_PIPELINE_ENABLED` | `true` | só informativo | Reportada como `full_document` em `/settings`. | O efeito real está no motor. |
| `RESULT_COMPACT_ENABLED` | `true` | só informativo | Reportada em `/settings`. | Nenhum outro código a lê. |
| `MCP_ENABLED` | `true` | só informativo | Reportada em `/settings`. | Não desliga o adaptador MCP. |

### Motor (cliente)

| Variável | Padrão | Status | O que faz | Observações |
|---|---|---|---|---|
| `CONVERTER_INTERNAL_URL` | `http://localhost:8000` | ativo | Endereço do motor visto pela API. | Usado em `converter.client.ts` e `engine-proxy.service.ts`. |
| `CONVERTER_INTERNAL_TOKEN` | `dev-internal-token-change-me` | ativo | Token enviado ao motor em `x-internal-token`. | Deve ser igual ao do motor. |
| `CONVERTER_TIMEOUT_MS` | `30000` | ativo | Timeout de cada chamada ao motor. | Mínimo de 1000 ms. |
| `CONVERTER_POLL_INTERVAL_MS` | `800` | ativo | Intervalo de consulta ao andamento. | Mínimo de 100 ms. |
| `CONVERTER_HEALTH_CACHE_MS` | `30000` | ativo | Cache da verificação de saúde do motor. | Mínimo de 1000 ms. |

### Armazenamento

| Variável | Padrão | Status | O que faz | Observações |
|---|---|---|---|---|
| `STORAGE_BACKEND` | `local` | ativo | `local` ou `s3`. | Valor inválido cai para `local`. |
| `STORAGE_LOCAL_ROOT` | `./data/storage` | ativo | Pasta local dos arquivos. | Resolvida em relação ao **diretório de execução** (`process.cwd()`), diferente do motor. |
| `S3_ENDPOINT` | nenhum | ativo com `s3` | URL do S3 ou MinIO. | |
| `S3_REGION` | `us-east-1` | ativo com `s3` | Região. | |
| `S3_ACCESS_KEY` | nenhum | ativo com `s3` | Chave de acesso. | |
| `S3_SECRET_KEY` | nenhum | ativo com `s3` | Segredo de acesso. | |
| `S3_BUCKET` | `pdf2x` | ativo com `s3` | Bucket. | |
| `S3_FORCE_PATH_STYLE` | `true` | ativo com `s3` | Estilo de caminho para o endpoint (necessário para MinIO). | Consta no `.env.example` com o padrão. |
| `S3_SECURE` | `false` | ativo com `s3` | Usa TLS. | |

### Retenção

| Variável | Padrão | Status | O que faz | Observações |
|---|---|---|---|---|
| `RETENTION_PDF_DAYS` | `7` | anunciado mas não aplicado | Anunciado em `/settings`. | Nenhum expurgo aplica o prazo. |
| `RETENTION_XLSX_DAYS` | `30` | anunciado mas não aplicado | Anunciado em `/settings`. | Mesmo caso. |
| `RETENTION_AUDIT_DAYS` | `90` | anunciado mas não aplicado | Anunciado em `/settings`. | Mesmo caso. |

---

## Interface web (Vite)

Caminhos: `apps/web/vite.config.ts` e `apps/web/src/lib/api.ts`. Lidas de `apps/web/.env*`, não da raiz.

| Variável | Padrão | Lido em | Status | O que faz | Observações |
|---|---|---|---|---|---|
| `VITE_API_BASE` | `/api/v1` | `apps/web/src/lib/api.ts` (build) | ativo | Base da API usada pelo SPA. | Embutida no bundle. Mudar exige novo build. |
| `VITE_API_PROXY_TARGET` | `http://localhost:3000` | `apps/web/vite.config.ts` (dev) | ativo no dev | Destino do proxy `/api` do servidor de desenvolvimento. | Use `http://localhost:8000` no modo standalone. Não tem efeito no build de produção. |

---

## Adaptador MCP

Caminho: `apps/mcp/src/config.ts`. Lê apenas `process.env`, como descrito em [Como a configuração é carregada](#como-a-configuração-é-carregada).

| Variável | Padrão | Status | O que faz | Observações |
|---|---|---|---|---|
| `PDF2X_API_BASE_URL` | `http://localhost:8000` | ativo | Raiz da API. Aceita com ou sem `/api/v1`. | O padrão aponta para o **motor** (standalone). No modo full, defina `http://localhost:3000`. |
| `PDF2X_DEVICE_ID` | nenhum (gerado e persistido) | ativo | Identidade do dispositivo. | Com o valor do `pdf2x.device_id` do navegador, as conversões do MCP aparecem no mesmo histórico da web. 8 a 128 caracteres: letras, números, `.`, `_`, `:`, `-`. |
| `PDF2X_CONFIG_DIR` | `~/.pdf2x` | ativo | Pasta do `identity.json` e do `submissions.jsonl`. | Deve ser caminho absoluto. Não versionar. |
| `PDF2X_ALLOWED_ROOTS` | diretório pessoal do usuário | ativo | Pastas (separadas por vírgula) que o MCP pode ler e gravar. | Cada entrada deve ser absoluta. Vazio usa o diretório pessoal. |
| `PDF2X_TRANSFER_CONCURRENCY` | `3` | ativo | Partes enviadas em paralelo, somadas entre documentos. | Entre 1 e 32. |
| `PDF2X_MCP_TRANSPORT` | `stdio` | ativo | `stdio` ou `http`. | Outro valor impede a inicialização. |
| `PDF2X_MCP_PORT` | `7801` | ativo com `http` | Porta do transporte HTTP (`/mcp`). | Entre 1 e 65535. |
| `PDF2X_MCP_HOST` | `127.0.0.1` | ativo com `http` | Interface do transporte HTTP. | Mantenha `127.0.0.1`. |

---

## Docker Compose

Caminho: `infra/docker-compose.yml`. O Compose **não** lê o `.env` da raiz por conta própria. Ele lê `infra/.env`, variáveis do shell, ou o arquivo passado com `--env-file`. Os serviços não usam `env_file`. Para usar o `.env` da raiz:

```
cd infra
docker compose --env-file ../.env up --build
```

Variáveis de interpolação usadas pelo Compose:

| Variável | Padrão no Compose | Obrigatória | O que faz | Observações |
|---|---|---|---|---|
| `CONVERTER_INTERNAL_TOKEN` | nenhum | sim | Token entre API e motor. | Falha no `up` se não estiver definida. |
| `JWT_SECRET` | nenhum | sim | Chave dos tokens da API. | Falha no `up` se não estiver definida. |
| `AUTH_MODE` | `optional` | não | Modo de autenticação da API. | |
| `ALLOWED_ORIGINS` | `http://localhost:8080` | não | Origens liberadas na API. | |
| `UPLOAD_MAX_BYTES` | `52428800` | não | Limite de arquivo único. | |
| `WEB_PORT` | `8080` | não | Porta publicada da web, em `127.0.0.1`. | |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `pdf2x` | não | Credenciais e banco do PostgreSQL. | Troque em qualquer uso fora da sua máquina. |
| `S3_ACCESS_KEY` / `S3_SECRET_KEY` / `S3_BUCKET` / `S3_REGION` | `minioadmin` / `minioadmin` / `pdf2x` / `us-east-1` | não | Credenciais e bucket do MinIO. | Troque as credenciais do MinIO. |
| `RETENTION_PDF_DAYS` / `RETENTION_XLSX_DAYS` / `RETENTION_AUDIT_DAYS` | `7` / `30` / `90` | não | Prazos anunciados. | Não aplicados. Veja [Retenção](#retenção). |
| `LOG_LEVEL` | `INFO` | não | Nível de log do motor. | |
| `CONVERTER_RENDER_DPI` | `300` | não | DPI de rasterização. | |
| `CONVERTER_OCR_ENABLED` | `true` | não | OCR ligado por padrão. | |
| `CONVERTER_OCR_MIN_CONFIDENCE` | `0.45` | não | Confiança mínima de palavra. | |

O serviço `automation` do Compose (executor de calendário, `python -m automation.cli`) usa a mesma imagem do motor, com `RUNTIME_MODE=full`, `AUTOMATION_EXECUTOR_ENABLED=true`, `AUTOMATION_POLL_SECONDS` (padrão `5`), `CONVERTER_PUBLIC_URL=http://api:3000` e a pasta `${SOURCE_ROOTS_DIR:-./sources}` montada como `/sources` somente leitura.

Valores **fixos** no Compose, que não podem ser trocados pelo `.env`: `RUNTIME_MODE=full` e `STORAGE_BACKEND=s3` no motor e na API, `CONVERTER_QUEUE=celery`, `CONVERTER_WORKERS=1` no motor, `API_HOST=0.0.0.0` e `API_PORT=3000` na API, `CONVERTER_CALLBACK_URL` apontando para `http://api:3000/api/v1/internal/hooks/converter`, `CONVERTER_TIMEOUT_MS=30000`, `S3_FORCE_PATH_STYLE=true`, `VITE_API_BASE=/api/v1` no build da web. O Compose também **não** define `CONVERTER_MAX_PAGES` nem `UPLOAD_MAX_PAGES`. O motor e o worker não publicam portas; só a web é exposta, em `127.0.0.1`.

---

## Segredos locais

Há quatro segredos. Dois deles têm padrões de desenvolvimento diferentes entre o motor e a API.

| Segredo | Padrão no motor | Padrão no NestJS | Precisa coincidir? |
|---|---|---|---|
| `CONVERTER_INTERNAL_TOKEN` | `dev-internal-token-change-me` | `dev-internal-token-change-me` | **Sim**. A API envia o token e o motor o confere. |
| `JWT_SECRET` | `dev-jwt-secret-change-me` | `dev-only-insecure-secret-change-me` | Os padrões **são diferentes**. No modo full, defina o mesmo valor nos dois. |

Os padrões existem para o modo standalone funcionar sem configuração. O motor avisa no início (`segredos com valor padrão de desenvolvimento em uso`) quando um deles fica no padrão. O aviso não impede a inicialização. O NestJS também avisa, mas com `NODE_ENV=production` ele **recusa iniciar** se `JWT_SECRET` ou `CONVERTER_INTERNAL_TOKEN` estiverem com o padrão (`apps/api/src/config/configuration.ts`). Antes de expor o serviço em qualquer rede, troque os dois.

No modo full com um único `.env` na raiz, os dois serviços leem o mesmo valor. Se você separar os arquivos, repita o mesmo valor em ambos.

**Observação sobre o JWT.** No código atual, não encontrei repasse do cabeçalho `Authorization` da API para o motor (`converter.client.ts`, `engine-proxy.service.ts`). Por isso, o `JWT_SECRET` compartilhado é uma boa prática de consistência, e não um requisito verificado do fluxo full.

**Como gerar um valor.** Com Python:

```
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

No PowerShell (funciona no Windows PowerShell 5.1):

```
$b = New-Object byte[] 48; [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); -join ($b | ForEach-Object { $_.ToString('x2') })
```

---

## Opções por conversão

Estas opções vêm no corpo da requisição de conversão e seguem `ConversionOptionsV2` em `packages/contracts/src/options.ts`. Os nomes são em snake_case. Opções não enviadas usam o padrão.

| Campo | Valores | Padrão | Status | Observações |
|---|---|---|---|---|
| `schema_version` | `2` | `2` | ativo | Única versão aceita. |
| `target_formats` | `xlsx`, `txt`, `csv`, `fields_xlsx`, `fields_csv` | PDF/planilha: todos; imagem: `txt`. | ativo | Lista vazia é recusada. Imagens só geram `txt`. |
| `ocr.enabled` | `true` ou `false` | `true` | ativo | Para PDFs deve permanecer `true`; `false` resulta em `HYBRID_REQUIRED`. |
| `ocr.languages` | lista de códigos, até 8 | `["por", "eng"]` | aceito, sem efeito | Não é usada pelo MiniCPM-OCR. |
| `ocr.dpi` | inteiro de 72 a 600, ou nulo | nulo (usa `CONVERTER_RENDER_DPI`) | aceito, sem efeito na rasterização | Entra na chave de checkpoint, mas no caminho de OCR observado a página é rasterizada sem este valor. |
| `ocr.strategy` | `auto`, `native`, `ocr`, `hybrid` | `auto` | aceito, sem efeito | Não é lida pelo motor. |
| `text.newline` | `lf`, `crlf` | `lf` | ativo | Fim de linha do TXT. |
| `text.page_separator` | `form_feed`, `marker`, `none` | `form_feed` | ativo | Separador entre páginas no TXT. |
| `text.include_table_text` | `true` ou `false` | `true` | ativo | Inclui o texto das tabelas no TXT. |
| `csv.profile` | `interoperable`, `excel_br` | `interoperable` | ativo | Perfil de formatação do CSV. |
| `csv.delimiter` | um caractere ou nulo | nulo (automático) | ativo | |
| `csv.formula_policy` | `safe`, `raw` | `safe` | ativo | `safe` é o padrão e protege contra fórmulas nas células; `raw` desliga essa proteção. |
| `csv.table_ids` | lista de IDs, ou nulo | nulo (todas) | ativo | Restringe quais tabelas saem no CSV. |
| `csv.value_mode` | `original`, `canonical` | `original` | ativo | |

**Teto de páginas.** As chaves `max_pages`, `maxPages`, `max_pages_per_document` e `page_limit` são recusadas com `INVALID_OPTION` quando recebem um valor (nulo é aceito e ignorado). Não há limite de páginas por requisição.

**Chaves desconhecidas.** Dentro de `ocr`, `text` e `csv`, chaves não previstas são recusadas (validação estrita). No nível de topo, há aceitação de campos planos antigos (`ocr_enabled`, `dpi`, `text_newline`, `csv_profile` e similares), por compatibilidade com clientes anteriores.

---

## Receitas

### Standalone local, OCR híbrido obrigatório

1. Instale o Ollama e o MiniCPM-OCR. Prepare/exporte os arquivos do PP-DocLayoutV3 e instale-os com o CLI:

   ```
   ollama pull openbmb/minicpm-ocr1.0:f16
   cd services\converter
   .venv\Scripts\pdf2x models install-layout --from-dir <pasta-do-modelo>
   ```

2. Crie o ambiente e instale as dependências do motor:

   ```
   cd services\converter
   python -m venv .venv
   .venv\Scripts\pip install -e ".[test]"
   ```

3. Gere a interface, para o motor servi-la:

   ```
   npm --prefix apps/web run build
   ```

4. Suba o motor em `http://127.0.0.1:8000`, ou use `starter-local-server.cmd` na raiz (ele cria o venv e instala as dependências na primeira execução):

   ```
   cd services\converter
   .venv\Scripts\python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
   ```

   A porta `CONVERTER_PORT` não muda nada: o uvicorn recebe `--port` na linha de comando.

### Assistente local

1. Instale os modelos:

   ```
   ollama pull qwen3.5:9b-q4_K_M
   ```

2. No `.env`, mantenha `ASSISTANT_ENABLED=true` e reinicie o motor. Mantenha `ASSISTANT_THINKING=false`. O assistente lê os text plans diretamente e verifica citações por página; não requer modelo de embeddings.

### Modo full local

1. Crie `<raiz>/.env` com o bloco de [modo full](#exemplos-de-env). Gere `JWT_SECRET` e `CONVERTER_INTERNAL_TOKEN` com os comandos de [Segredos locais](#segredos-locais).

2. Crie as tabelas da API:

   ```
   npm --prefix apps/api run db:push
   ```

3. Em três terminais:

   ```
   cd services\converter
   $env:RUNTIME_MODE="full"; .venv\Scripts\python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
   ```

   ```
   npm --prefix apps/api run start:dev
   ```

   ```
   npm --prefix apps/web run dev
   ```

4. A interface fica em `http://localhost:5173`, com o proxy `/api` apontando para a API na porta 3000. Se o proxy precisar de outro destino, defina `VITE_API_PROXY_TARGET` em `apps/web/.env`.

### Docker Compose

```
cd infra
docker compose --env-file ../.env up --build
```

A interface fica em `http://localhost:8080`. Para mudar a porta, defina `WEB_PORT` no `.env`. O Compose publica só `127.0.0.1:${WEB_PORT}`.

### Mudar portas

| O que mudar | Onde |
|---|---|
| Porta do motor | `CONVERTER_PORT` no `starter-local-server.cmd`; no uvicorn manual, mude `--port`. Mude também `CONVERTER_INTERNAL_URL` da API e `VITE_API_PROXY_TARGET` da web, se necessário. |
| Porta da API | `API_PORT`, e `VITE_API_PROXY_TARGET` da web para acompanhar. |
| Porta da web no Compose | `WEB_PORT`. |
| Porta do MCP HTTP | `PDF2X_MCP_PORT`. |

### MCP com a mesma identidade do navegador

1. Abra a interface no navegador e, no console do DevTools, rode `localStorage.getItem('pdf2x.device_id')`.
2. Defina `PDF2X_DEVICE_ID` com esse valor no ambiente do host MCP, junto com `PDF2X_API_BASE_URL`. Em modo full, use `http://localhost:3000`:

   ```json
   "env": {
     "PDF2X_API_BASE_URL": "http://localhost:3000",
     "PDF2X_DEVICE_ID": "<valor de pdf2x.device_id>"
   }
   ```

3. As conversões feitas pelo MCP passam a aparecer no histórico da interface.

---

## Pontos de atenção

Itens que o código contradiz ou que podem surpreender quem lê a configuração.

1. **Teto de páginas no motor.** `CONVERTER_MAX_PAGES` e `UPLOAD_MAX_PAGES` nunca recusam nem truncam documentos no motor. Com `LARGE_DOCUMENT_PIPELINE_ENABLED=false`, o inspetor só registra um aviso. No NestJS, `UPLOAD_MAX_PAGES` se aplica sempre que é definida e rejeita com `TOO_MANY_PAGES`.
2. **Opções de OCR aceitas e ignoradas.** `ocr.languages`, `ocr.strategy` e, no caminho observado, `ocr.dpi`. Veja [Opções por conversão](#opções-por-conversão).
3. **Retenção não é aplicada.** Os três prazos aparecem em `/settings`, e os de XLSX e auditoria são gravados como metadado, mas nada apaga arquivos. Trate-os como informação.
4. **Limites de envio anunciados.** `MAX_FILES_PER_BATCH` e `UPLOAD_PART_MAX_BYTES` aparecem em `/settings`, mas nada os impõe. `UPLOAD_CONCURRENCY` nem chega a ser anunciada: a web usa 3 fixo.
5. **Dois nomes para o mesmo conceito de validade do token.** `JWT_EXPIRES_IN=7d` no NestJS e `JWT_EXPIRES_IN_SECONDS=604800` no motor. Ajuste os dois se mudar um deles.
6. **Padrões de modo diferentes.** `RUNTIME_MODE` é `standalone` no motor e `full` no NestJS. No motor, o valor decide se o executor de automação roda no processo standalone e aparece em `/capabilities`.
7. **MCP aponta para o motor por padrão.** `PDF2X_API_BASE_URL` padrão é `http://localhost:8000`. Em modo full, defina `http://localhost:3000`.
8. **Vite não lê o `.env` da raiz.** `VITE_API_BASE` e `VITE_API_PROXY_TARGET` precisam estar em `apps/web/.env`, ou no ambiente do shell.
9. **Caminhos relativos ao diretório de execução.** O NestJS resolve `.env` e `STORAGE_LOCAL_ROOT` em relação a onde o processo roda. O motor resolve os seus caminhos em relação a `services/converter/`.
10. **Variáveis que não são lidas do `.env`.** `LOG_JSON` precisa ser variável de processo. `CONVERTER_OCR_ENGINE` e `TESSERACT_CMD` não fazem parte do caminho híbrido MiniCPM.
11. **CORS vazio libera tudo.** `ALLOWED_ORIGINS=` vazio faz o motor aceitar qualquer origem.
12. **Compose não lê o `.env` da raiz sozinho.** Use `--env-file ../.env`, como em [Docker Compose](#docker-compose).
13. **Segredos de desenvolvimento.** Os quatro segredos têm padrões públicos no código. Troque-os antes de expor qualquer serviço.
