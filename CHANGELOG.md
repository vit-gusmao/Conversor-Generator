# Changelog

Todas as mudanças relevantes deste projeto são documentadas aqui.

O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/), e o
projeto adota [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

Esta entrega cobre a versão Web standalone (SPA + FastAPI) e seus contratos; não
inclui build, instalador ou publicação do aplicativo Electron.

### Adicionado

- Fluxo Web de anexos e respostas do assistente com citações por documento.
- Lotes, ZIP consolidado, histórico filtrado e exportações de campos CSV/XLSX.
- Importação de fontes autorizadas, execução de automações e saída espelhada com
  CSV consolidado.
- Detecção PP-DocLayoutV3 via ONNX, OCR híbrido MiniCPM e reconciliação de
  proveniência de células.
- Cobertura browser-real P2–P6 e testes backend de bundles, automação e assistente.

### Corrigido

- Corrida na criação de sessão anônima com o mesmo `device_id`.
- Exportações em lote com `storage_key` no worker; seleção integral do histórico
  inclui `ids_only` e `origin` no modo standalone.
- Ciclo de vida de modelos: Qwen e MiniCPM enviam `keep_alive=0`; os padrões de
  configuração exigem descarregamento após a chamada.
- Zod atualizado para `4.6.7`, com chaves explícitas em `z.record` nos contratos.

### Segurança e validação

- Auditoria de produção do bundle Web e dos contratos sem advisories; avisos
  restantes estão em dependências de teste. NestJS `full` mantém findings
  documentados e não integra o launch standalone.
- Testes finais registrados em `docs/TESTING.md`. O runtime local foi iniciado
  apenas em loopback; publicação externa e Electron estão fora deste escopo.

## [1.0.0] - 2026-11-16

### Adicionado

- Primeira versão pública da plataforma Conversor Generator, uma conversão
  documental auditável.
- **Motor de conversão** (`services/converter`, FastAPI): inspeção de PDF
  (criptografia, conteúdo ativo, limites), extração de texto nativo, OCR por
  página, layout e ordem de leitura, extração de campos `Rótulo: valor`, tabelas
  (lattice, stream, híbrida, Docling opcional), reconciliação multipágina,
  normalização de tipos, geração de XLSX e auditor do arquivo gerado.
- **Entradas e saídas**: PDF nativo, digitalizado e híbrido; imagens (PNG, JPEG,
  BMP, WebP, TIFF, GIF e outros codecs suportados). Saídas XLSX, TXT e CSV, geradas
  a partir do mesmo modelo intermediário.
- **Auditoria**: eventos encadeados por hash, manifesto com SHA-256, cobertura por
  página, proveniência célula a célula, quarentena de artefatos reprovados.
- **OCR**: GLM-OCR via Ollama (opcional, local), Tesseract e RapidOCR, com
  degradação explícita quando nenhum motor está disponível.
- **Assistente local (opcional)**: RAG sobre conversões do próprio usuário, com
  citações validadas pelo backend, usando Qwen3.5-4B via Ollama. Desativado por
  padrão.
- **API pública** (`/api/v1`) com dois modos de execução: `standalone` (FastAPI,
  SQLite, disco local, fila em threads) e `full` (NestJS 11 + Prisma com
  PostgreSQL ou SQLite, proxy para o motor, filas Celery/Redis opcionais, S3/MinIO
  opcional).
- **Interface** (`apps/web`, React 19 + Vite 7): upload com validação, progresso
  em tempo real por SSE com retomada, visualização do resultado e auditoria em 12
  abas.
- **Sessão local por navegador**: identidade por dispositivo, sem cadastro e sem
  senha, com isolamento de proprietário em todos os endpoints.
- **Pacote de contratos** (`packages/contracts`) com tipos zod e especificação
  OpenAPI.
- **Infraestrutura**: `infra/docker-compose.yml` (PostgreSQL, Redis, MinIO, motor,
  worker Celery, API e nginx), imagens Docker da API, do motor e da interface.
- **Documentação** em `docs/`: arquitetura, conversão, auditoria, banco,
  API e estratégia de testes.
- **Publicação**: `vercel.json` para a interface como SPA, workflow de integração
  contínua (`.github/workflows/ci.yml`) e guia de publicação em `docs/DEPLOY.md`.

### Conhecido e não implementado

- Estado `REVIEW_REQUIRED` e endpoint de revisão humana: ausentes. Veja
  [docs/FLOW.md](docs/FLOW.md#limitações-e-divergências-conhecidas).
- OCR por célula ou linha existe no componente, mas ainda não é acionado pelo
  pipeline.
- A execução com Docker Compose não foi verificada no ambiente de construção.

## Não publicado — plano 01 (OCR híbrido obrigatório)

### Adicionado
- Pipeline híbrido obrigatório em toda página: texto nativo duplo (pdfplumber +
  PyMuPDF), render PyMuPDF em PNG, imagens embutidas extraídas, layout
  PP-DocLayoutV3 e leitura MiniCPM-OCR por região com zoom adaptativo e
  cobertura completa (`coverage_ratio` no audit).
- Coordenador de modelos (`llm/coordinator.py`) para o revezamento OCR ↔
  assistente sob `OLLAMA_MAX_LOADED_MODELS=1`, com estado em
  `GET /api/v1/models/activity`.
- `pdf2x models install-layout`, `pdf2x roots grant/list/revoke` e status do
  modelo de layout em `/health/ready`.
- Cache VLM LRU em disco (`HYBRID_CACHE_MAX_MB`) e fingerprint de checkpoint
  completo (modelo OCR, manifest do layout, parâmetros de zoom/fusão).
- Clientes falsos determinísticos (`OLLAMA_FAKE=1`) para testes e e2e.
- `THIRD_PARTY_LICENSES.md` (AGPL do PyMuPDF documentado — D16).

### Alterado
- OCR padrão: `openbmb/minicpm-ocr1.0:f16` (via `/api/chat`), com prompt por
  categoria (texto/tabela/fórmula) e geometria ancorada nas palavras nativas.
- Fusão determinística por região (§4): agree/mixed/ocr_only/native_untrusted/
  native_plus_raster/ocr_preferred/table_vlm registrada na tabela `decisions`.
- Orientação da página: hint 0/90/180/270 (180 e 270 agora são alcançáveis).
- ENGINE_VERSION 2.0.0 e checkpoint SCHEMA_VERSION 2 (checkpoints antigos são
  ignorados com segurança).

### Removido
- Motor GLM-OCR (`glm-ocr*`, `gemma*` rejeitados com `OCR_MODEL_DEPRECATED`),
  variáveis `GLMOCR_*`, `CONVERTER_OCR_CALL_TIMEOUT_SECONDS` e o extra
  `glmocr-sdk`. `pypdfium2` sai do caminho de OCR e das dependências.
