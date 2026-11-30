# Estratégia de testes

## Pré-requisitos

- Python 3.11 ou superior (`requires-python` em `services/converter/pyproject.toml`).
  A CI usa 3.12.
- Node.js 22 para `apps/mcp` (`engines` do pacote) e Node.js 20 ou superior para
  os demais pacotes (`engines` do `package.json` da raiz). O `.nvmrc` da raiz fixa a
  versão usada pela CI.
- Ollama acessível e `openbmb/minicpm-ocr1.0:f16` são necessários para executar
  OCR híbrido real. Os testes unitários usam respostas determinísticas e não
  precisam de Ollama. O Tesseract não é o mecanismo OCR do conversor.
- Dependências Python de teste: `pip install -e ".[test]"` em `services/converter`.
- Ollama com o modelo `openbmb/minicpm-ocr1.0:f16` é necessário apenas nos
  testes opt-in que exercitam o serviço real (veja abaixo).

## Corpus de referência

Os PDFs são **gerados** a cada execução por
`services/converter/tests/fixtures/generate_pdfs.py`. Isso mantém o texto e a
geometria exatos conhecidos, sem binários opacos no repositório.

| Fixture | O que exercita | Resultado esperado |
| --- | --- | --- |
| `simple_field` | um campo | aba `Dados`, coluna `Nome` |
| `multi_fields` | vários campos em linhas | 4 colunas, 1 registro |
| `inline_fields` | vários pares na mesma linha | 4 colunas, `001245` como texto |
| `fields_below` | rótulo e valor em linhas separadas | associação correta |
| `multiline_value` | valor em 3 linhas | uma única célula |
| `two_columns` | duas colunas geométricas | 4 colunas, data tipada |
| `bordered_table` | lattice | 3×3 tipada, moeda com formato |
| `borderless_table` | stream/alinhamento | 4×3, colunas separadas |
| `transposed_table` | tabela `Campo \| Valor` | registro com 4 campos |
| `multipage_table` | continuação entre 3 páginas | 6 linhas em uma aba |
| `free_text` | parágrafos | aba `Texto`, sem cabeçalhos inventados |
| `mixed_report` | formulário + tabela + texto | 3 abas |
| `rotated_page` | `/Rotate 90` | texto lido na orientação correta |
| `scanned_page` | sem camada textual | OCR híbrido obrigatório; resultado depende do modelo |
| `hybrid_page` | texto + imagem | OCR visual da região e texto nativo preservado |
| `mixed_native_scan` | página nativa + página só imagem | texto nativo preservado e região processada por OCR |
| `native_plus_blank` | página nativa + página em branco | `validated` (branco não degrada) |
| `encrypted_pdf` | senha | `ENCRYPTED_PDF` |
| `not_a_pdf` | assinatura inválida | `INVALID_FILE` |

## Comandos

| Comando | Pacote | Observação |
| --- | --- | --- |
| `python -m pytest services/converter/tests -q` (ou `npm run test:py` na raiz) | motor Python | a CI roda `pytest tests -q` dentro de `services/converter` |
| `npm --prefix apps/api test` (ou `npm test` na raiz, que também roda a interface) | API NestJS, testes unitários (Jest) | inclui `options.spec.ts` |
| `npm --prefix apps/api run test:e2e` | API NestJS, testes e2e (Jest) | inclui `test/e2e/batches.e2e-spec.ts`. **Não roda na CI.** |
| `npm --prefix apps/web test` | interface (Vitest) | `vitest run` |
| `npm run test:mcp` (ou `npm --prefix apps/mcp test`) | adaptador MCP | compila antes (`pretest`) e roda `dist-test/tests/*.test.js`. Roda no job `mcp` da CI. |
| `npm run test:desktop` (ou `npm --prefix apps/desktop test`) | shell Electron (Vitest) | roda no job `desktop` da CI (Linux, com `ELECTRON_SKIP_BINARY_DOWNLOAD=1`). |

No Windows, use `services/converter/.venv\Scripts\python -m pytest tests -q` a
partir de `services/converter`.

### Integração contínua

O workflow `.github/workflows/ci.yml` roda em `push` e `pull_request` para `main`,
com cinco jobs:

| Job | O que roda |
| --- | --- |
| `web` | build dos contratos, build da interface e `npm --prefix apps/web test` |
| `api` | build dos contratos, `db:generate`, typecheck e `npm --prefix apps/api test` |
| `converter` | `pip install -e ".[test]"`, depois `pytest tests -q` |
| `desktop` | `npm --prefix apps/desktop ci`, `npm test` e build (tsc), em Linux |
| `mcp` | `npm --prefix apps/mcp ci` e `npm run test:mcp` |

A CI **não roda** os testes e2e da API (`npm --prefix apps/api run test:e2e`) nem o
teste de documentos grandes (opt-in, veja abaixo). Rode esses comandos localmente
antes de mudar essas áreas.

O empacotamento Windows não roda no `ci.yml`. Ele fica no workflow separado
`.github/workflows/desktop.yml` (`windows-latest`, em `workflow_dispatch` e em tags
`v*`): cria o venv do motor, roda os testes Python, instala o extra `ocr`, roda os
testes e o build do desktop, executa `scripts/build-desktop.ps1`, executa
`scripts/smoke-desktop.ps1 -RequireGuard` sobre `apps/desktop/release/win-unpacked` e
publica o artefato `conversor-generator-windows-x64`.

## Suítes

| Arquivo | Escopo |
| --- | --- |
| `test_normalization.py` | tipos, locale, moeda, identificadores, fórmula |
| `test_label_detection.py` | segmentação rótulo/valor, seções |
| `test_tables.py` | lattice, stream, transposição, continuação |
| `test_pipeline.py` | conversão ponta a ponta por fixture |
| `test_excel.py` | writer + auditor (imagem, fórmula, divergência) |
| `test_api.py` | contrato HTTP, SSE, auth, idempotência, auditoria |
| `test_ocr_minicpm.py` | MiniCPM-OCR: cliente Ollama `/api/show` e `/api/chat`, parsers, retry e probe |
| `test_audit_fixes.py` | regressões da auditoria: fórmula, cobertura, campos, tabelas, moeda, conciliação, caracteres ilegais, locale |
| `test_consolidated_sheet.py` | aba consolidada `Todos os dados`: união de colunas, proveniência `Aba`/`Página`, ausência de aba duplicada em documento com uma tabela, arquivo único com todas as abas |
| `test_stress_rules.py` | regras reveladas pelo stress: camada de texto invisível, separador decimal por valor, números acima de 15 dígitos como texto, prosa que não é tabela, linha deslocada, tabela sem geometria, precisão do Excel |
| `test_local_app.py` | aplicação local: rotas `/internal` e docs expostas, cookie de sessão `HttpOnly; SameSite=Lax`, `/api/v1/health/ready` sem vazar hosts ou caminhos |

No frontend, `src/lib/api-base.test.ts` cobre a precedência `VITE_API_BASE` > `/api/v1`.

A quantidade de testes muda com o código. Não há contagem fixa neste documento:
a saída dos comandos acima é a referência.

## Suítes de lotes, fila e documentos grandes

Estas suítes cobrem o processamento em lote, a fila durável, os checkpoints, a
exportação TXT/CSV, a imagem como entrada, o conhecimento e o assistente. A coluna
"Comando" é a forma de rodar cada uma.

| Suíte | Comando | Cobre |
| --- | --- | --- |
| Contratos/opções (TS) | `npm --prefix apps/api test` (`options.spec.ts`) | Paridade de opções, rejeição de `max_pages` |
| Paridade (Python) | `pytest tests/test_options_parity.py` | Mesma fixture do lado TS |
| Lotes/upload (Python) | `pytest tests/test_batches_api.py` | 1.001 itens, replay, partes, hash, abort, cancelamento |
| Lotes/upload (NestJS, e2e) | `npm --prefix apps/api run test:e2e` (`batches.e2e-spec.ts`) | Mesmo contrato no modo `full` |
| Fila durável | `pytest tests/test_durable_queue.py` | Fence, lease expirado, cancelamento antes da publicação |
| Checkpoints | `pytest tests/test_page_checkpoints.py` | Retomada sem refazer OCR, invalidação, corrupção |
| Resultado compacto | `pytest tests/test_result_overview.py` | Overview independente do nº de células, paginação de abas |
| UI do resultado | `npm --prefix apps/web test` (`ResultPage.test.tsx`) | Um seletor, uma prévia, parcial/quarentena visíveis |
| Fila no navegador | `npm --prefix apps/web test` (`upload-queue.test.ts`, `BatchPage.test.tsx`) | 1.001 itens sem perda, imagem→TXT, selagem |
| Exportação TXT | `pytest tests/test_text_export.py` | Unicode/emoji, form feed, marcador, CRLF, offsets em code points, tabela sem duplicação, página falha/branca |
| Exportação CSV | `pytest tests/test_csv_export.py` | perfis interoperable/excel_br, aspas, fórmula segura, número negativo, ZIP + manifesto, `NO_TABLES_FOUND` |
| Entrada de imagem | `pytest tests/test_image_input.py` | PNG/JPEG/BMP/GIF/TIFF/WebP, multipágina, EXIF, transparência, limites de quadro/pixel, assinatura |
| Imagem → TXT | `pytest tests/test_image_pipeline.py` | Imagem → TXT com motor simulado; falha explícita sem OCR e sem texto reconhecido |
| Contexto do assistente | `pytest tests/test_assistant_context.py tests/test_assistant_window_reader.py` | Seleção de documentos, leitura em janelas e orçamento de contexto sem índice de recuperação |
| Anexos do assistente | `pytest tests/test_assistant_attachments.py` | Ciclo de anexos, propriedade, conversão e citações |
| Assistente | `pytest tests/test_assistant.py` | Streaming, citação válida, abstenção sem fonte, modo desativado, falha recuperável |
| Publicação | `pytest tests/test_publication.py` | Aviso publicável, falha fatal em quarentena, qualidade `failed` nunca publica |
| API de exportação | `pytest tests/test_api_upgrade.py` | `/capabilities`, exports TXT/CSV + download, texto paginado, reexport CRLF/marcador, alvo inválido |

### Documentos grandes (opt-in)

```powershell
$env:PDF2X_RUN_LARGE="1"; $env:PDF2X_LARGE_PAGES="10000"
.venv\Scripts\python -m pytest tests/test_large_documents.py -q -s
```

Gera um PDF nativo com marcador único por página e exige: todas as páginas
1..N presentes, zero páginas falhas, ausência de `PAGES_NOT_PROCESSED`, marcador
da última página presente no plano de texto. Sem `PDF2X_RUN_LARGE=1` os testes
são *skipped* — e um skip **não** é aprovação de escala.

O teste com OCR real em 10.000 páginas exige GPU e modelo local. Ele não faz parte
da CI. É uma homologação manual: não há registro versionado dos resultados neste
repositório. Ao executá-la, anote data, máquina, versão do motor e resultado.

## Testando o MiniCPM-OCR (híbrido por região)

O cliente MiniCPM (`engine/ocr/minicpm.py`) é testado em dois níveis:

1. **Cliente (unitário, sem rede)** — `test_ocr_minicpm.py` injeta transporte
   (`poster=`/`getter=`) e cobre o contrato POST de `/api/show`, payload de
   `/api/chat`, prompts, opções, parsers, respostas vazias, HTTP e retry.
2. **Probe real (opt-in)** — `python scripts/vlm_smoke.py` verifica conexão,
   presença do modelo e reconhecimento de uma imagem usando o Ollama local.
   O teste requer `openbmb/minicpm-ocr1.0:f16` carregado e pode consumir memória
   e tempo de inferência.

Os testes do pipeline que não exercitam OCR usam `internal_test_mode=True` e
substitutos controlados. Esse modo é interno aos testes e não desativa o
preflight de conversões públicas.

## O que cada camada garante

**Motor**

- toda fixture válida gera XLSX **sem** `xl/media/`, sem desenho e sem fórmula;
- toda célula planejada corresponde ao valor escrito;
- todo bloco de texto tem destino (`destination is not None`);
- a cadeia de hash verifica;
- páginas digitalizadas exigem o OCR híbrido; indisponibilidade do modelo falha
  explicitamente sem inventar dados;
- página sem texto recuperável → `partial` + `unrecognized_regions` (warn);
  página em branco legítima **não** degrada a qualidade;
- linha de campo (`Nome: Fulano Exemplo`) nunca é tratada como título de seção;
- linha de dados (`Ciclano Exemplo 29/01/2025`) nunca é tratada como título
  de seção;
- cabeçalho de tabela desenhado sem régua interna é redistribuído por coluna;
- número grudado na célula vizinha (`Treinamento 2` + Qtd vazio) é separado;
- texto com modo de renderização invisível (`3 Tr`) não é confundido com texto
  visível: com imagem, o OCR visual prevalece; sem imagem, o texto é preservado
  e sinalizado;
- valores de AcroForm viram campos do workbook (rótulo visual recuperado);
- a cópia temporária criada para normalizar `/Rotate` é removida ao final.

**API**

- upload inválido → 400; conversão alheia → 403; duplicata idempotente → mesmo id;
- `download` antes do fim → 409;
- SSE entrega eventos com `id` e permite retomada;
- auditoria expõe eventos, página, células e exportação JSON/TXT;
- rotas internas exigem token.

**Frontend**

- validação de arquivo, navegação, 12 abas de auditoria, parsing de erro,
  retomada de SSE.

## Como adicionar um caso

1. Escreva um builder em `generate_pdfs.py` com geometria determinística.
2. Registre em `BUILDERS`.
3. Adicione a expectativa em `test_pipeline.py` (abas, cabeçalhos, valores).
4. Rode `pytest -q` e depois o smoke visual:

```bash
cd services/converter
.venv/Scripts/python scripts/smoke_run.py nome_da_fixture
```

## Métricas que importam

- **cobertura textual**: blocos recuperados com destino documentado (100% nas
  fixtures).
- **precisão**: medida contra o gabarito do corpus de stress, descrito na seção
  [Stress contra o corpus dourado](#stress-contra-o-corpus-dourado-3208-pdfs).
  As fixtures são um gabarito parcial (valores exatos verificados nos testes).
  Cobertura textual não é prova de precisão.
- **desempenho**: `duration_ms` por execução e por fase são persistidos.

## E2E Web contra backend real

O projeto agora mantém cenários Playwright em `apps/web/e2e`, usando um backend
FastAPI e dados temporários. Para executar localmente, instale os navegadores
Playwright uma vez e rode:

```powershell
npm --prefix packages/contracts ci
npm --prefix packages/contracts run build
Push-Location apps/web
npm ci
npx playwright install chromium
npm run e2e
Pop-Location
```

Os cenários integrados P2–P4 foram executados nesta árvore contra backend real,
com diretórios de dados isolados e sem usar o corpus local de PDFs:

| Fluxo | Evidência | Resultado |
| --- | --- | --- |
| P2: prévia/exportação de campos e artefatos (`upload-download.spec.ts`) | upload, CSV/XLSX de campos, TXT e workbook completo | 1/1 aprovado |
| P3: pacote ZIP consolidado (`upload-download.spec.ts`) | polling até `ready`, consolidado de 3 PDFs, ZIP de 2 históricos e isolamento 404 entre dispositivos | 2/2 aprovado após correção do worker |
| P3: seleção do histórico (`history-select-all-live-backend.spec.ts`) | filtros, 1.000 IDs e aviso de truncamento | 1/1 aprovado |
| P4: automação de fonte (`automation-live-backend.spec.ts`, `automation-output-live-backend.spec.ts`) | wizard, concessão de raiz, validação/importação, execução manual, pausa/retomada; espelha 3 XLSX e gera CSV de 3 linhas na pasta autorizada | 2/2 aprovado; sem conflitos |
| P5: assistente e anexos (`assistant-live-backend.spec.ts`, `assistant-live-cancellation.spec.ts`) | status ready, resposta/citação persistidas, upload PDF inválido, cancelamento e reabertura | 3/3 aprovado |
| P6: robustez da interface (`ui-live-backend-p6.spec.ts`) | cancelamento contra API real, shell utilizável após recurso ausente, navegação responsiva em 375/768/1280 px | 3/3 aprovado |

P3 passou também no teste residual de 3 PDFs depois da correção de `get_storage`
no worker; o caso confirma ordem do consolidado e 404 para outro dispositivo.
O cenário de seleção integral do histórico com filtros passou 1/1 com 1.000 IDs e
aviso de truncamento. O fluxo P4 de saída recursiva passou com três XLSX espelhados
e CSV consolidado de três linhas, sob a raiz concedida.
P5 e P6 passaram conjuntamente em 6/6 cenários Playwright. P5 usa resposta
determinística de modelo fake isolado (`ASSISTANT_PORT=1`); isso confirma o fluxo
da interface e API. A suíte Python final pós lifecycle de modelos passou com
**854 aprovados, 4 ignorados e 137 avisos**.

### Smoke local da release Web (2026-11-30)

O pacote atual foi construído em staging isolado e servido somente em
`127.0.0.1:8000`; não há evidência de publicação pública, túnel ou serviço Windows.
O runtime usa Python 3.13 isolado, banco SQLite migrado em cópia, `APP_DATA_DIR`
durável e SPA com hash verificado. A origem e o backup consistente foram
preservados para rollback; nenhum PDF do corpus foi usado.

| Verificação | Resultado |
| --- | --- |
| Readiness | `/health` e `/api/v1/health/ready` retornaram `200`; uploads aceitos, OCR habilitado e manifesto do layout ONNX válido. |
| Qwen3.5 9B real | Chat Web com TXT sintético respondeu `QWEN-4827-ORANGE [D1 p.1]`; a citação apontou para o próprio TXT. Configuração do runtime: `ASSISTANT_NUM_GPU=99`, contexto 2048, saída máxima 512, batch 32. |
| MiniCPM-OCR real | Conversão de PDF sintético image-only concluiu como `validated`; página `scan`, `text_source=ocr`, 40 caracteres OCR e token sintético correto. O modelo PP-DocLayoutV3 ONNX estava habilitado. |
| Ciclo de vida Ollama | `ASSISTANT_KEEP_ALIVE=0` e `OCR_VLM_KEEP_ALIVE=0` são enviados por requisição. O daemon isolado usa limite de um modelo carregado; `ollama ps` ficou vazio após cada chamada. |
| Memória no smoke | Qwen GPU: headroom de commit mínimo 2,73 GiB e VRAM livre mínima 9.118 MiB. MiniCPM: headroom mínimo 5,24 GiB e VRAM livre mínima 13.932 MiB. Qwen em CPU foi interrompido preventivamente por headroom abaixo de 2 GiB; o pagefile não foi alterado. |

O smoke prova que os dois modelos funcionaram separadamente nesta máquina e com
entradas sintéticas pequenas. Não é benchmark de throughput, validação do corpus,
nem garantia de margem de memória para uso concorrente; o serviço descarrega o
modelo depois da chamada para evitar residência simultânea de Qwen e MiniCPM.

## Auditoria de dependências

Snapshot de `npm audit` em 2026-11-30, depois de atualizar Zod nos contratos:

| Árvore | Audit de produção | Resultado completo | Estado |
| --- | --- | --- | --- |
| `packages/contracts` | 0 | 0 | Zod `4.6.7`; os contratos, build e 19 testes passaram. |
| `apps/web` | 0 | 3 (2 critical, 1 moderate) | Os avisos restantes estão em Vitest `3.2.7`, `@vitest/mocker` e `tinypool`, dependências de teste; não são incluídos no bundle de produção. A correção proposta pelo audit exige major upgrade do Vitest e ficou fora desta entrega. |
| `apps/api` (modo NestJS `full`) | 4 high | 7 (4 high, 3 moderate) | Inclui Prisma/configuração e dependências transitivas. Essa stack não faz parte do launch standalone FastAPI; a superfície `full` permanece com pendência de auditoria. |

Zod foi atualizado após o audit identificar risco de consumo excessivo de memória
em validação de arrays: a versão corrigida indicada pelo advisory é `4.6.6` ou
posterior ([GHSA-mrhx-c7xc-m3w5](https://github.com/advisories/GHSA-mrhx-c7xc-m3w5));
os contratos usam `4.6.7`. Os resultados de auditoria refletem os lockfiles
verificados nessa data e devem ser repetidos antes de uma publicação futura.

## Limites da validação desta release

- A validação do corpus está suspensa. O smoke sintético real do MiniCPM passou,
  mas não mede qualidade em lote, throughput ou acurácia no corpus.
- `docker compose up` e publicação pública/túnel não foram executados.
- Instalação em Windows limpo, assinatura de código, auto-update e medições de
  memória em cenários grandes não foram validados.

## Stress contra o corpus dourado (3208 PDFs)

O corpus de stress é **local**: a pasta `stress/pdfs` **não faz parte do
repositório** (ela está no `.gitignore`, em `/stress/`). Sem essa pasta, o
harness não roda; os testes do repositório não dependem dela, porque
`test_stress_rules.py` pina regras gerais do motor, não arquivos do corpus.

O corpus tem 9 packs e 64 categorias. Cada pack traz um `GABARITO.jsonl`, que
declara, para cada PDF, o conteúdo lógico que **deve** sair (campos e linhas de
tabela) e o tratamento esperado nos casos negativos (criptografado, corrompido,
vazio, texto invisível, camada de texto não confiável).

`services/converter/scripts/stress_gabarito.py` converte cada PDF de
`stress/pdfs` pelo pipeline real e **pontua** o resultado contra o gabarito. Não
apenas executa: cada documento recebe uma nota por métrica.

| Métrica | Como é medida |
| --- | --- |
| `expectation_ok` | a classe do caso foi tratada corretamente (tabela abaixo) |
| `fields.ratio` | valores esperados encontrados **na coluna certa** |
| `fields.extraction_ratio` | valores encontrados em qualquer coluna (extração ok, estrutura errada) |
| `table.row_ratio` / `cell_ratio` | linhas/células esperadas reproduzidas |
| `absent_from_source` | valores declarados que o PDF **não imprime** (gabarito genérico) — fora do denominador |
| `not_in_source` | tabela esperada que o documento não imprime — não pontuada |

Fair-play contra falsos defeitos: o conteúdo real do arquivo (camada textual +
valores de AcroForm) é consultado antes de exigir um valor. O que não está no
arquivo não é cobrado do conversor.

| `expectativa` | Aprova quando |
| --- | --- |
| `dados_visiveis` | campos ≥ 99% na coluna certa e tabela ≥ 90% (quando impressa) |
| `camada_de_texto_nao_confiavel` | idem — os valores visuais (OCR) prevalecem sobre a camada oculta |
| `texto_nao_visivel` | idem **e** issue `INVISIBLE_TEXT_LAYER` registrada |
| `pdf_sem_dados` | falha `NO_CONTENT`, zero dado inventado |
| `solicitar_senha_para_extrair` | falha `ENCRYPTED_PDF` |
| `tratamento_de_pdf_corrompido` | falha controlada, sem exceção |

### Comandos

Execute a partir de `services/converter` (no Windows, `.venv\Scripts\python`):

```bash
# extração nativa (rápido)
.venv/Scripts/python scripts/stress_gabarito.py --root ../../stress/pdfs --order asc

# digitalizados + híbridos, retomável e com orçamento de tempo
.venv/Scripts/python scripts/stress_gabarito.py --root ../../stress/pdfs --ocr --budget 3600

# triagem rápida: 2 documentos por categoria
.venv/Scripts/python scripts/stress_gabarito.py --root ../../stress/pdfs --per-category 2

# amostra: os 10 primeiros documentos, com os três formatos de saída
.venv/Scripts/python scripts/stress_gabarito.py --root ../../stress/pdfs --limit 10 --formats xlsx,txt,csv
```

| Flag | Função | Padrão |
| --- | --- | --- |
| `--root CAMINHO` | pasta com os packs de PDF e os `GABARITO.jsonl` | `stress/pdfs` na raiz do repositório |
| `--order asc\|desc\|name` | ordem de execução; `asc` exercita os documentos leves antes dos pesados | `asc` |
| `--ocr` | inclui documentos digitalizados e híbridos (OCR) | desligado |
| `--only-ocr` | processa apenas os documentos que o gabarito marca como OCR obrigatório | desligado |
| `--per-category N` | limita a N documentos por categoria (triagem) | sem limite |
| `--limit N` | processa apenas os N primeiros documentos depois dos filtros | `0` (sem limite) |
| `--categories A,B` | filtra por trecho do nome do arquivo ou da pasta da categoria (lista separada por vírgula) | todas |
| `--formats A,B` | formatos de saída gerados em cada conversão (`xlsx`, `txt`, `csv`) | `xlsx,txt` |
| `--max-pages N` | valor repassado ao pipeline. **Sem efeito na prática:** o pipeline de documento inteiro ignora o teto (veja [CONVERSION.md](CONVERSION.md#documentos-grandes-sem-teto-de-páginas)) | `500` |
| `--budget SEGUNDOS` | orçamento de tempo da execução; `0` = sem orçamento | `0` |
| `--live` / `--no-live` | imprime cada marco de página durante a conversão | `--live` |
| `--state CAMINHO` | arquivo de estado retomável | `services/converter/data/stress_gabarito.json` |
| `--report CAMINHO` | relatório agregado, reescrito a cada documento | `services/converter/data/stress_gabarito_report.json` |
| `--rerun` | ignora resultados já gravados no estado | desligado |

O estado é retomável (`--state`) e o relatório (`--report`) é reescrito a cada
documento, com agregados por categoria, falhas nomeadas e códigos de issue. Uma
execução interrompida continua de onde parou. Use `--rerun` para refazer tudo.

### Resultados medidos

Resultados medidos em 2026-11-16 (corpus local de 3208 PDFs; OCR em amostra
estratificada: 5 documentos por categoria digitalizada).

| Grupo | Docs | Aprovação | Campos | Tabelas |
| --- | --- | --- | --- | --- |
| nativo | 1400 | 98,1% | 100,0% | 99,6% |
| extremo (vazio/cripto/corrompido/invisível) | 300 | 100% | — | — |
| híbrido, sem OCR | 500 | 60,0% | 85,7% | 100% |
| digitalizado, sem OCR | 1000 | 0% (esperado) | — | — |
| **todos, sem OCR** | 3208 | **61,7%** | 61,7% | 50,9% |
| **quem não depende de OCR** | 1700 | **98,5%** | 93,9% | 91,3% |

Sem OCR, antes → depois: expectativa geral **58,4% → 61,7%**; híbrido **35% → 60%**
(valores atuais na tabela acima).

Com OCR — amostra estratificada (100 docs, 5 por categoria digitalizada):

| Métrica | Antes | Depois |
| --- | --- | --- |
| Aprovação | 40% | 57% |
| Campos | 92,9% | 93,5% |
| Tabelas | 54% | 70,7% |
| Categorias 5/5 com tabela 100% | 2 | 6 |

As seis categorias que chegaram a 100% de tabela são: baixo contraste, rotação
180°, sombra lateral, texto miúdo, desbotado e binarizado.

O pass completo com OCR (1000 docs, ~2 h) **não foi executado integralmente**;
os números com OCR vêm apenas da amostra estratificada acima.

### Limitações da medição

- Campos são o ponto forte. As tabelas caem exatamente nas classes em que a
  tinta não segmenta (desfocado, sombra lateral, texto miúdo, binarizado,
  resolução abaixo de ~6 px por glifo).
- Nessas classes, a tabela é reconstruída pelo padrão do texto quando o grid é
  limpo; quando não é, o resultado fica registrado como parcial em vez de
  inventado.
- O resultado com OCR vem de **amostra**, não do corpus inteiro.
- Os números dependem do corpus local, que não é versionado: reproduzir a
  medição exige o mesmo corpus.

## Web, fontes, planilhas e agendador

### Suítes determinísticas (CI)

| Suíte | Comando | Cobre |
| --- | --- | --- |
| Python | `.venv/Scripts/python.exe -m pytest tests -q` | contratos v3, migrações, leitores XLSX/CSV, fontes/snapshots, importador, calendário/claims, executor, fila durável e diagnóstico de modelos |
| API (Jest) | `npm --prefix apps/api test` | opções/fingerprints, validação de arquivo, paridade de contrato |
| API (e2e) | `npm --prefix apps/api run test:e2e` | contratos HTTP, eventos, lotes, fontes/agendas, anexos do chat, status do assistente, submissões internas idempotentes e rejeição das rotas antigas de indexação |
| Web (Vitest) | `npm --prefix apps/web test` | telas de Fontes/Agendamentos, validação de upload, upload queue |
| Electron (fora do escopo desta release Web) | `npm --prefix apps/desktop test` | não executado nesta entrega |

### Testes de integração e manuais

- `scripts/smoke-upgrade.ps1` sobe o backend real (entry point congelável) em um
  `APP_DATA_DIR` temporário e exercita: readiness, health, SPA na raiz,
  capabilities, sessão, concessão de raiz, validação, importação e agendamento.
  Resultado medido nesta máquina: readiness em ~1,6 s; importação `completed`
  com 1 arquivo; `run-now` terminando em `no_changes` (dedup correto).
- Empacotamento/instalador Electron: não executados nem incluídos nesta release Web.

### Limites desta release Web

- A validação do corpus está suspensa; o smoke sintético do MiniCPM não é um
  benchmark de qualidade em lote.
- `docker compose up`, publicação pública/túnel, instalação limpa do Windows,
  assinatura de código e auto-update não foram validados nesta entrega.
- A empacotagem e os testes do Electron estão fora do escopo desta release Web.
