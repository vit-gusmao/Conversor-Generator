# Conversor Generator

[![CI](https://github.com/vit-gusmao/Conversor-Generator/actions/workflows/ci.yml/badge.svg)](https://github.com/vit-gusmao/Conversor-Generator/actions/workflows/ci.yml)
![Node 22](https://img.shields.io/badge/Node-22-339933?logo=node.js&logoColor=white)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)

> Converta PDFs e imagens em planilhas e textos, com a origem de cada célula
> registrada até a página, a região e o motor que a produziu.

**Conversor Generator** é uma plataforma de conversão documental auditável. Ela
transforma o texto recuperável de um documento em artefatos organizados: campos
viram colunas, registros viram linhas, tabelas viram abas e o restante vira
arquivos TXT/CSV. Para cada valor, a auditoria guarda de onde ele veio e para
onde foi.

> **Escopo desta entrega:** interface Web e backend local standalone. O código
> Electron permanece no repositório, mas não faz parte da validação nem do pacote
> desta entrega.

> **Projeto 100% local.** Tudo roda na sua máquina:
>
> - Não há hospedagem em nuvem, túnel, conta de usuário nem telemetria.
> - Por padrão, todos os serviços escutam em `127.0.0.1` (somente sua máquina).
> - Os arquivos, o banco e os resultados ficam em pastas locais (veja
>   [Onde ficam seus arquivos](#onde-ficam-seus-arquivos)).
> - O OCR híbrido (MiniCPM-OCR via Ollama) e o assistente (qwen3.5:9b) rodam localmente. Nada é
>   enviado a serviços externos para converter um documento.
> - Não há limite de páginas por documento. O limite de tamanho do upload é
>   configurável (padrão de 50 MiB).

---

## Fontes por caminho, planilhas e agendamentos

Além do upload tradicional, o projeto agora aceita **planilhas XLSX/CSV** e
**pastas autorizadas** no computador que executa o conversor, com importação
manual ou **agendada** (diária ou por intervalo), histórico e retomada após
quedas.

- Telas novas: **Fontes** (`/sources`) e **Agendamentos** (`/schedules`).
- A interface Web é servida pelo FastAPI no modo local ou pelo Nginx no modo
  Compose; este repositório não configura hospedagem pública.
- Comportamento detalhado, políticas de atraso/sobreposição, limites de formatos
  e flags: [docs/SOURCES_AND_AUTOMATION.md](docs/SOURCES_AND_AUTOMATION.md).

O navegador nunca ganha acesso ao disco ao digitar um caminho: raízes são
concedidas explicitamente pelo operador local, e o backend
continua validando dono, raiz e caminho real em cada leitura.

## Sumário

- [Visão geral](#visão-geral)
  - [Principais recursos](#principais-recursos)
  - [Limitações conhecidas](#limitações-conhecidas)
- [Como funciona](#como-funciona)
- [Onde ficam seus arquivos](#onde-ficam-seus-arquivos)
- [Arquitetura](#arquitetura)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Requisitos](#requisitos)
- [Início rápido](#início-rápido)
- [Variáveis de ambiente](#variáveis-de-ambiente)
- [Testes](#testes)
- [Execução com Docker](#execução-com-docker)
- [Repositório e CI](#repositório-e-ci)
- [Documentação](#documentação)
- [Licença](#licença)

---

## Visão geral

### Principais recursos

- **Entradas:** PDF nativo, PDF digitalizado, PDF híbrido (texto e imagem) e
  imagens (PNG, JPEG, BMP, WebP, TIFF, GIF, entre outros codecs suportados).
- **Lotes:** envie vários arquivos por vez; cada um vira uma conversão
  independente. O envio é retomável por partes de 8 MiB, e os lotes são
  persistentes (`/batches`), com itens idempotentes por `client_item_id`.
- **Sem teto de páginas:** o documento inteiro é processado, com checkpoint por
  página e retomada sem repetir OCR quando a execução é interrompida.
- **Servidor MCP próprio** (`apps/mcp`): um cliente LLM envia vários documentos,
  acompanha o lote e baixa os artefatos sem usar a interface web. Veja
  [apps/mcp/README.md](apps/mcp/README.md).
- **Saídas:** XLSX, TXT e CSV, além de exports XLSX/CSV de campos, geradas a
  partir dos resultados já extraídos (o OCR roda uma vez por execução).
- **Baixar vários resultados:** ZIP com formatos escolhidos ou um XLSX/CSV
  consolidado de campos para lotes e conversões selecionadas. A geração é
  assíncrona, o browser permite baixar manualmente após ficar pronto e os bytes
  expiram em 24 horas.
- **Extração de campos:** pares `Rótulo: valor` viram colunas, sem dicionário
  fixo de rótulos. Valores em várias linhas permanecem em uma única célula.
- **Tabelas:** detecção por bordas (lattice), por alinhamento (stream), híbrida
  e, opcionalmente, via Docling. Tabelas transpostas viram registros e tabelas
  continuadas entre páginas são unificadas quando há evidência suficiente.
- **Normalização:** datas, moedas com `Decimal` (o símbolo do documento é
  preservado), percentuais, identificadores (CPF, CNPJ, CEP etc.) como texto e
  zeros à esquerda preservados. Texto iniciado por `=` nunca vira fórmula.
- **Aba consolidada `Todos os dados`:** quando há duas ou mais abas estruturais,
  uma aba extra reúne todas as linhas com a união das colunas e as colunas
  `Aba` e `Página` de origem. O download continua sendo um único `.xlsx`.
- **Robustez:** texto invisível (`3 Tr`/`7 Tr`) é detectado, valores de AcroForm
  viram dados, tabelas sem bordas são reconstruídas pelo padrão do texto, o
  separador decimal é decidido por valor e o OCR testa a orientação da página
  nas duas direções.
- **Auditoria:** eventos encadeados por hash, manifesto com SHA-256, cobertura
  por página e proveniência célula a célula. A interface exibe a auditoria em
  12 abas.
- **Publicação com quarentena:** o auditor reabre o XLSX e reprova imagens,
  fórmulas ou divergências em relação ao plano. Falha fatal bloqueia o download
  do artefato; o diagnóstico continua acessível.
- **Progresso em tempo real:** eventos por SSE com retomada por `Last-Event-ID`.
  É possível cancelar e refazer uma conversão.
- **OCR híbrido obrigatório (plano 01):** toda página passa por texto nativo
  duplo (pdfplumber + PyMuPDF), render PyMuPDF, layout PP-DocLayoutV3 e leitura
  visual por região com o MiniCPM-OCR (Ollama). Sem o modelo ou o serviço, o
  run falha com código explícito — nunca degrada em silêncio.
  O caminho de conversão PDF não faz fallback para Tesseract/RapidOCR. Sem OCR
  ou layout, a conversão falha com código explícito.
- **Assistente local (opcional):** usa Qwen3.5 9B via Ollama para responder com
  citações por documento e página. Text plans cabem diretamente no contexto;
  documentos maiores são lidos em janelas com verificação literal dos trechos.
  O coordenador alterna o Qwen com o OCR local. Conversões funcionam sem o
  assistente.
- **Sessão local, sem conta:** cada navegador tem uma identidade própria e vê
  apenas as próprias conversões. Não há cadastro, login nem senha.

### Limitações conhecidas

O projeto detalha suas limitações em [docs/CONVERSION.md](docs/CONVERSION.md),
[docs/AUDIT.md](docs/AUDIT.md) e [docs/OPERATIONS.md](docs/OPERATIONS.md). Pontos
principais:

**Qualidade e escopo**

- Não há garantia de acerto de 100%. A auditoria mede **cobertura** (texto
  recuperado com destino) e não **precisão**, que só é medida contra um gabarito.
- O estado `REVIEW_REQUIRED` e o endpoint de revisão humana **não existem**. Veja
  [docs/FLOW.md](docs/FLOW.md#limitações-e-divergências-conhecidas).
- O VLM de OCR devolve texto (e tabelas HTML/Markdown); a geometria vem das
  palavras nativas alinhadas e da projeção de tinta. Toda decisão de fusão
  (agree/mixed/ocr_only/…) fica registrada na auditoria.
  reconstruída de forma determinística e a confiança é constante; ambas ficam
  registradas na auditoria.
- `ocr.languages` e `ocr.strategy` são aceitos, mas não são aplicados.
- O OCR por célula ou linha existe no componente, mas o pipeline ainda não o aciona.

**Armazenamento e limpeza**

- Os prazos de retenção (`RETENTION_*`, informados em `/settings`) **não são
  aplicados**: nada é apagado automaticamente. A limpeza é manual; veja
  [docs/OPERATIONS.md](docs/OPERATIONS.md).
- As partes de upload são mantidas após a conclusão do envio.
- Excluir uma conversão remove apenas `output.xlsx` e `audit.json.gz`. O original,
  os checkpoints e as demais saídas permanecem em disco.

**Limites e modos**

- No modo `standalone`, o envio simples de arquivo único (`POST /api/v1/conversions`) tem teto do menor valor entre `UPLOAD_MAX_BYTES` e `CONVERTER_MAX_PDF_BYTES` (50 MiB por padrão). Lotes e envio por partes não têm teto de tamanho de documento. No NestJS, o teto por item de lote é `UPLOAD_MAX_FILE_BYTES`, que vem vazio (sem teto).
- `MAX_FILES_PER_BATCH` existe na configuração, mas não é aplicada.
- No modo Celery (Docker Compose), não há retomada por checkpoint.

**Segurança e implantação**

- Os segredos padrão (`JWT_SECRET`, `CONVERTER_INTERNAL_TOKEN`) são strings
  públicas de desenvolvimento. Para uso local estrito, funcionam; se a porta for
  exposta fora da máquina, troque os valores.
- A execução com Docker Compose **não foi executada** no ambiente em que o
  projeto foi construído. Os modos sem container foram executados e testados.

---

## Como funciona

Visão resumida de uma conversão, do navegador até os arquivos gerados. O fluxo
detalhado, com estados e eventos, está em [docs/FLOW.md](docs/FLOW.md).

1. **Abra a interface.** No modo `standalone`, use `http://127.0.0.1:8000`. No
   modo `full` ou no Docker Compose, use o endereço indicado na
   [seção de início rápido](#início-rápido).
2. **Sessão anônima.** O navegador recebe um identificador de dispositivo: o
   cookie HttpOnly `pdf2x_device_id` (definido pela API) e o `localStorage`
   `pdf2x.device_id` (usado pela interface). Todas as conversões ficam associadas a
   ele; outro navegador não vê essas conversões.
3. **Envio.** Você escolhe um arquivo ou um lote. O tipo e o tamanho são validados
   no navegador e no servidor. Arquivos enviados por partes de 8 MiB são
   retomáveis: cada parte tem seu hash, e o documento inteiro é verificado ao
   concluir o envio.
4. **Fila local.** Cada arquivo vira uma conversão na fila do próprio computador:
   pool de threads (`CONVERTER_QUEUE=inline`, padrão) ou Celery com Redis, no
   Docker Compose.
5. **Inspeção.** O motor verifica criptografia, conteúdo ativo e limites, e
   classifica cada página como nativa, digitalizada ou híbrida.
6. **Extração.** Texto nativo é lido direto do PDF. Páginas digitalizadas passam
   pelo OCR híbrido (MiniCPM-OCR por região via Ollama). Layout e ordem de leitura
   são reconstruídos, e cada página grava um checkpoint.
7. **Estruturação.** O motor extrai campos `Rótulo: valor`, detecta tabelas,
   reconcilia tabelas que continuam entre páginas e normaliza datas, moedas,
   percentuais e identificadores.
8. **Geração e auditoria.** XLSX, TXT e CSV saem do mesmo modelo intermediário.
   O auditor reabre o XLSX gerado: se houver imagem, fórmula ou divergência em
   relação ao plano, o artefato vai para quarentena e não é liberado para download.
9. **Progresso.** Cada etapa emite eventos por SSE. Se a conexão cair, o navegador
   retoma a partir do último evento (`Last-Event-ID`). Você pode cancelar e refazer
   a conversão.
10. **Resultado e exportações.** A tela de resultado mostra o resumo, a prévia da
    planilha e a auditoria em 12 abas. Os downloads (XLSX, TXT, CSV e os demais
    artefatos da execução) ficam disponíveis quando passam pela publicação.

```mermaid
flowchart TD
    A["1. Abrir a interface<br/>127.0.0.1"] --> B["2. Sessão anônima<br/>identificador do navegador"]
    B --> C["3. Envio<br/>arquivo ou lote, por partes de 8 MiB"]
    C --> D["4. Fila local<br/>inline ou Celery/Redis"]
    D --> E["5. Motor: inspeção<br/>criptografia, conteúdo ativo, tipo de página"]
    E --> F["6. Extração<br/>texto nativo, OCR, layout, checkpoints"]
    F --> G["7. Estruturação<br/>campos, tabelas, normalização"]
    G --> H["8. Geração e auditoria<br/>XLSX, TXT, CSV, quarentena"]
    H -->|"SSE: progresso"| I["9. Progresso na interface<br/>cancelar ou refazer"]
    H --> J["10. Resultado, prévia e downloads<br/>exportações da execução"]
```

---

## Onde ficam seus arquivos

Nada é gravado fora das pastas do projeto e do perfil do navegador. Os caminhos
abaixo são relativos à pasta de execução de cada serviço, que é o padrão do
modo `standalone`.

```
services/converter/data/                       modo standalone (padrão)
├── converter.db                               banco SQLite: conversões, execuções, auditoria
├── storage/
│   ├── documents/<owner>/<sha256>.<ext>       originais enviados
│   ├── uploads/<upload_id>/                   partes do envio por partes
│   └── runs/<run_id>/                         resultados de uma execução
│       ├── output.xlsx
│       ├── text_plan.json.gz
│       ├── audit.json.gz
│       ├── exports/                           TXT e CSV
│       └── pages/                             checkpoints por página
└── work/                                      cópias temporárias de trabalho

apps/api/prisma/data/api.db                    modo full: banco da API (SQLite)
apps/api/data/storage/                         modo full: disco local da API
```

| Onde | Modo ou ambiente | O que fica lá |
| --- | --- | --- |
| `services/converter/data/` | `standalone` | banco do motor, originais, partes de envio, resultados, checkpoints |
| `apps/api/prisma/data/api.db` e `apps/api/data/storage/` | `full` (SQLite e disco local) | banco da aplicação (conversões, lotes, eventos) e arquivos da API |
| Volumes `pgdata`, `miniodata`, `redisdata` | Docker Compose | PostgreSQL, objetos do MinIO (S3) e Redis |
| `localStorage` `pdf2x.device_id` e `pdf2x.auth` | navegador | identidade do dispositivo e sessão |
| IndexedDB `pdf2x-uploads` | navegador | apenas metadados dos envios em andamento |

Para entender o que cada pasta contém, como fazer backup e como limpar espaço,
veja [docs/STORAGE.md](docs/STORAGE.md) e [docs/OPERATIONS.md](docs/OPERATIONS.md)
(backup, limpeza, logs e diagnóstico).

---

## Arquitetura

```mermaid
flowchart LR
    Browser["Navegador<br/>127.0.0.1"] -->|"HTML, JS, SSE, upload, download"| Web["apps/web<br/>React + Vite (SPA)"]
    Web -->|"/api/v1 (VITE_API_BASE)"| API["apps/api<br/>NestJS 11 (modo full)"]
    API -->|"x-internal-token<br/>/internal/v1"| Conv["services/converter<br/>FastAPI + pipeline"]
    Web -.->|"modo standalone:<br/>o mesmo processo serve SPA e /api/v1"| Conv
    API --> DBA[("Banco da API<br/>SQLite ou PostgreSQL")]
    Conv --> DBC[("Banco do motor<br/>SQLite ou PostgreSQL")]
    Conv --> Store[("Armazenamento<br/>disco local ou S3/MinIO")]
    Conv --> Hybrid["Híbrido: PyMuPDF + layout PP-DocLayoutV3<br/>+ MiniCPM-OCR por região"]
    Conv -.->|"opcional"| Ollama["Ollama<br/>MiniCPM-OCR e assistente qwen3.5:9b"]
    Conv -.->|"CONVERTER_QUEUE=celery"| Redis[("Redis + worker Celery")]
```

Dois modos com o mesmo contrato de API (`/api/v1`):

| Modo | Quem responde `/api/v1` | Banco | Fila | Arquivos |
| --- | --- | --- | --- | --- |
| `standalone` | FastAPI (converter) | SQLite | pool de threads (`inline`) | disco local |
| `full` | NestJS (apps/api) | PostgreSQL ou SQLite | `inline` ou Celery/Redis | disco local ou S3/MinIO |

Cada banco e cada tabela têm um único dono de escrita: o gateway NestJS escreve
a aplicação (usuários, conversões, eventos) e o motor Python escreve a evidência
(execuções, proveniência, auditoria). Detalhes em
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) e [docs/DATABASE.md](docs/DATABASE.md).

---

## Estrutura do repositório

```
.
├── apps/
│   ├── api/                  NestJS 11 + Prisma: identidade, ownership, lotes, uploads, SSE, proxy do motor
│   ├── mcp/                  servidor MCP (stdio ou HTTP local): envio multi-arquivo, acompanhamento e download
│   └── web/                  React 19 + Vite 7: fila de upload, lote, progresso, resultado, auditoria (12 abas)
├── packages/
│   └── contracts/            tipos zod e openapi/public-api.yaml (fonte única do contrato)
├── services/
│   └── converter/            motor Python (FastAPI): inspeção, OCR, layout, campos, tabelas, XLSX, auditoria
├── infra/
│   ├── docker-compose.yml    stack local: PostgreSQL, Redis, MinIO, motor, worker, API e interface
│   └── postgres/init.sql     criação dos bancos usados pela stack
├── docs/                     arquitetura, fluxo, armazenamento, operação, configuração, conversão, auditoria, API, testes, deploy, desktop, fontes e agendamentos
├── scripts/                  build-desktop.ps1 (pacote Windows) e smoke-desktop.ps1 (verificação do pacote)
├── starter-local-server.cmd  inicializador para Windows (modo standalone)
├── .env.example              modelo de variáveis de ambiente
└── package.json              scripts de raiz (install:all, build, test, test:py, test:mcp)
```

---

## Requisitos

| Ferramenta | Versão | Observação |
| --- | --- | --- |
| Node.js | 22 | a versão está em `.nvmrc`; as imagens Docker usam `node:22-alpine` |
| npm | acompanha o Node | os projetos Node usam `package-lock.json` |
| Python | 3.11 ou superior (3.12 recomendado) | `requires-python >=3.11`; 3.12 é a versão usada no CI e na imagem Docker do motor |
| Git | qualquer versão recente | para clonar o repositório |
| Ollama | necessário para PDF | com `openbmb/minicpm-ocr1.0:f16` instalado; também pode servir o modelo do assistente |
| PP-DocLayoutV3 | necessário para PDF | modelo local instalado e validado pelo CLI `pdf2x models install-layout` |
| Docker | opcional | para o `infra/docker-compose.yml` e para as imagens da API, do motor e da interface |

---

## Início rápido

Os comandos abaixo são executados a partir da raiz do repositório, salvo indicação
em contrário. Em Windows, use `\` nos caminhos do venv. Em Linux e macOS, use `/`.

### 1. Configurar o ambiente

```bash
cp .env.example .env          # Windows (cmd): copy .env.example .env
```

O motor Python e a API leem o `.env` da raiz. Para uso local, os valores padrão
funcionam sem alteração. Em `STORAGE_LOCAL_ROOT`, prefira um caminho absoluto se
quiser que os arquivos fiquem fora da pasta do projeto. Se a porta for exposta
fora da máquina, troque `JWT_SECRET` e `CONVERTER_INTERNAL_TOKEN` (gere com
`openssl rand -hex 32`). Veja [Variáveis de ambiente](#variáveis-de-ambiente).

### 2. Modo `standalone` (um processo, sem Docker)

Um único processo FastAPI serve a API pública em `/api/v1` e a interface
compilada. Requer Python 3.11 ou superior (3.12 recomendado) e Node 22.

```bash
# (a) motor Python (acrescente ,migrate para Alembic)
cd services/converter
python -m venv .venv
.venv\Scripts\pip install -e ".[test]"        # Linux/macOS: .venv/bin/pip install -e ".[test]"

# (b) interface (gera apps/web/dist, servido pelo FastAPI)
npm --prefix ../../packages/contracts ci
npm --prefix ../../packages/contracts run build
cd ../../apps/web
npm ci
npm run build

# (c) subir o servidor
cd ../../services/converter
.venv\Scripts\python -m uvicorn api.main:app --host 127.0.0.1 --port 8000   # Linux/macOS: .venv/bin/python ...
```

Abra <http://127.0.0.1:8000>. Endereços úteis:

- `/`: interface web
- `/api/v1`: API pública
- `/docs`: documentação interativa (OpenAPI)
- `/internal/v1`: API interna do motor, protegida por `x-internal-token`
- `/health`: verificação de saúde

**No Windows**, o arquivo `starter-local-server.cmd` automatiza esses passos em
um clone novo: localiza Python 3.11+ (prefere 3.12; instala o 3.12 com `winget` se
não houver), cria o venv em `services\converter\.venv` quando ele não existe,
instala as dependências (extras `ocr` e `migrate`) e só reinstala quando
`pyproject.toml` muda; compila a interface se `apps\web\dist` não existir
(exige Node.js 20.19+ ou 22+; instala o
Node.js LTS com `winget` se necessário); sobe o servidor em `127.0.0.1:8000`,
aguarda a resposta de `/health` (até 90 s) e abre o navegador. Dê um duplo clique
nele, ou rode `starter-local-server.cmd --no-browser` para não abrir o navegador.
`--rebuild-web` recompila a interface. A porta pode ser trocada pela variável de
ambiente `CONVERTER_PORT`, e a pasta do venv pela `CG_VENV_DIR`. O starter define
`AUTOMATION_EXECUTOR_ENABLED=true` quando a variável não está definida, para que os
agendamentos funcionem. Um venv compartilhado existente nunca é removido pelo
starter: se estiver inválido ou desatualizado, o inicializador tenta um venv
isolado em `services\converter\.venv-launcher-<hash-do-pyproject>`. Se esse
ambiente já existir mas não passar na validação, a inicialização falha sem alterá-lo;
aponte `CG_VENV_DIR` para uma pasta nova e vazia. Para parar o servidor, feche a janela
"Conversor Generator - servidor" ou use `Ctrl+C` nela. O RapidOCR não é instalado
em Python 3.15 (o extra tem marcador `python_version < '3.15'`).

Toda conversão PDF exige o MiniCPM-OCR no Ollama e o modelo PP-DocLayoutV3.
O starter informa se o MiniCPM está instalado, mas cada conversão também faz um
preflight e falha com código explícito se Ollama, modelo ou layout estiverem
indisponíveis. O OCR passa por todas as páginas, inclusive páginas com texto
nativo. O uso de GPU do MiniCPM é decidido pelo Ollama; confirme com `ollama ps`.
Em Python 3.15, instale o backend alternativo de layout com
`pip install -e "services/converter[layout-dev]"`; esse backend usa
Transformers, PyTorch e torchvision e pode executar em CPU.

```bash
ollama pull openbmb/minicpm-ocr1.0:f16
ollama list
# após preparar os arquivos do PP-DocLayoutV3:
pdf2x models install-layout --from-dir <pasta-do-modelo>
```

Detalhes do motor em [docs/CONVERSION.md](docs/CONVERSION.md#fase-04--ocr-híbrido-obrigatório).

### 3. Modo `full` (gateway NestJS + motor Python)

```bash
npm run install:all                                   # contracts + api + web
cd services/converter && python -m venv .venv && .venv/Scripts/pip install -e ".[test]" && cd ../..

# terminal 1: motor em modo full, sem API pública própria (127.0.0.1:8000)
cd services/converter
RUNTIME_MODE=full .venv/Scripts/python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
#   PowerShell: $env:RUNTIME_MODE="full"; .venv\Scripts\python -m uvicorn api.main:app --host 127.0.0.1 --port 8000

# terminal 2: API pública NestJS (127.0.0.1:3000)
cd apps/api
npm run db:generate
npm run db:push
npm run build
npm run start:prod

# terminal 3: interface em modo de desenvolvimento (http://localhost:5173)
cd apps/web && npm run dev
```

Abra <http://localhost:5173>. Em `full`, o navegador fala com o NestJS (`:3000`),
que valida o upload, autentica, persiste a tarefa, transmite o SSE e delega a
conversão ao FastAPI por `x-internal-token`. O motor não é exposto ao navegador.

O servidor de desenvolvimento do Vite faz proxy de `/api` conforme o modo
(P6-A6/D5): `standalone` aponta para o motor Python em `http://localhost:8000`
e `full` para o NestJS em `http://localhost:3000`:

```bash
npm --prefix apps/web run dev:standalone   # proxy → http://localhost:8000 (padrão)
npm --prefix apps/web run dev:full         # proxy → http://localhost:3000
```

Na inicialização, o Vite testa `GET /health` no destino e imprime um aviso
claro se não houver resposta. `VITE_API_PROXY_TARGET` sobrescreve qualquer
dos dois padrões.

### 4. Docker Compose (stack completa, não executada no ambiente de construção)

```bash
cd infra
export CONVERTER_INTERNAL_TOKEN=$(openssl rand -hex 32)   # PowerShell: $env:CONVERTER_INTERNAL_TOKEN = ...
export JWT_SECRET=$(openssl rand -hex 32)
docker compose up --build
# http://localhost:8080
```

Serviços: `postgres`, `redis`, `minio`, `minio-init`, `converter`, `worker`
(Celery), `automation` (executor de agendamentos, `python -m automation.cli`, com
a pasta `SOURCE_ROOTS_DIR` montada como `/sources` somente leitura), `api` (NestJS)
e `web` (nginx + SPA). Apenas `web` publica uma porta,
e ela fica restrita a `127.0.0.1` (`WEB_PORT`, padrão `8080`). `CONVERTER_INTERNAL_TOKEN`
e `JWT_SECRET` são obrigatórios: o Compose recusa iniciar sem eles. O Compose lê
variáveis de `infra/.env`. Veja `infra/docker-compose.yml` e
[docs/DEPLOY.md](docs/DEPLOY.md).

> Nota de transparência: o ambiente em que este projeto foi construído não possui
> Docker. A composição foi escrita e revisada, mas **não foi executada**.

### 5. Servidor MCP (opcional)

O `apps/mcp` permite que um cliente LLM envie documentos e baixe os resultados.
Ele é opcional e não é necessário para usar a interface web.

```bash
npm run install:mcp
npm run build:mcp
npm run test:mcp
```

O transporte padrão é `stdio`. O modo HTTP escuta em `127.0.0.1` (`PDF2X_MCP_HOST`,
porta `PDF2X_MCP_PORT`). Configuração, ferramentas e exemplos de cliente estão em
[apps/mcp/README.md](apps/mcp/README.md).

---

## Variáveis de ambiente

O arquivo [`.env.example`](.env.example) lista todas as variáveis com comentários.
Esta tabela resume as mais importantes com os padrões do código. A referência
completa está em [docs/CONFIGURATION.md](docs/CONFIGURATION.md).

| Variável | Padrão | Função |
| --- | --- | --- |
| `RUNTIME_MODE` | `standalone` | `standalone` (motor responde `/api/v1`) ou `full` (a API NestJS responde `/api/v1`) |
| `API_HOST` | `127.0.0.1` | endereço em que a API NestJS escuta |
| `API_PORT` | `3000` | porta da API NestJS |
| `CONVERTER_PORT` | `8000` | porta do motor Python |
| `PDF2X_MCP_HOST` | `127.0.0.1` | endereço do transporte HTTP do servidor MCP |
| `ALLOWED_ORIGINS` | `http://localhost:5173,http://localhost:3000` | origens da interface liberadas no CORS, separadas por vírgula, sem barra final |
| `AUTH_MODE` | `optional` | `optional` cria sessão por dispositivo; `required` exige JWT nas rotas protegidas. `POST /auth/anonymous` responde 201 em qualquer modo, nos dois serviços |
| `JWT_SECRET` | valor de desenvolvimento público | segredo HMAC dos tokens; troque se a porta for exposta |
| `CONVERTER_INTERNAL_TOKEN` | valor de desenvolvimento público | token de `x-internal-token` entre API e motor; precisa ser igual nos dois lados |
| `CONVERTER_DATABASE_URL` | `sqlite:///./data/converter.db` | banco do motor (SQLite ou `postgresql+psycopg://...`) |
| `API_DATABASE_URL` | `file:./data/api.db` | banco da API (SQLite, relativo a `apps/api/prisma/`) |
| `API_POSTGRES_URL` | (vazio) | banco da API em PostgreSQL, usado com `schema.postgres.prisma` |
| `CONVERTER_INTERNAL_URL` | `http://localhost:8000` | URL do motor, vista pela API (modo `full`) |
| `CONVERTER_QUEUE` | `inline` | `inline` (pool de threads) ou `celery` (requer Redis e o worker) |
| `CONVERTER_WORKERS` | `2` | concorrência do pool `inline` |
| `CONVERTER_TASK_TIMEOUT_SECONDS` | `0` | prazo global por documento; `0` desativa (o timeout é por unidade) |
| `STORAGE_BACKEND` | `local` | `local` (disco) ou `s3` (S3/MinIO) |
| `STORAGE_LOCAL_ROOT` | `./data/storage` | raiz do armazenamento local |
| `S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_REGION`, `S3_SECURE` | (vazio) / `pdf2x` / (vazio) | credenciais e endpoint do S3/MinIO; usados só com `STORAGE_BACKEND=s3` |
| `UPLOAD_MAX_BYTES` | `52428800` (50 MiB) | limite de tamanho por arquivo enviado |
| `UPLOAD_PART_BYTES` | `8388608` (8 MiB) | tamanho de cada parte no envio por partes |
| `UPLOAD_MAX_PAGES` | (obsoleta) | no motor, nunca recusa nem trunca; no NestJS, define um teto que gera `TOO_MANY_PAGES` |
| `CONVERTER_OCR_ENABLED` | `true` | padrão de OCR por conversão; PDFs falham se o OCR for desligado |
| `OCR_VLM_MODEL`, `OCR_VLM_HOST`, `OCR_VLM_PORT` | `openbmb/minicpm-ocr1.0:f16`, `127.0.0.1`, `11434` | MiniCPM-OCR obrigatório via Ollama |
| `LAYOUT_MODEL_DIR`, `LAYOUT_BACKEND` | `{data_dir}/models/layout/pp-doclayoutv3`, `auto` | modelo de layout obrigatório e backend ONNX/Transformers |
| `ASSISTANT_ENABLED` | `true` | assistente local com Ollama e Qwen3.5 9B |
| `RETENTION_PDF_DAYS`, `RETENTION_XLSX_DAYS`, `RETENTION_AUDIT_DAYS` | `7` / `30` / `90` | prazos informativos exibidos em `/settings`; **não são aplicados** |
| `VITE_API_BASE` | `/api/v1` | base da API compilada na interface (**em tempo de build**) |
| `VITE_API_PROXY_TARGET` | `http://localhost:8000` (standalone) / `http://localhost:3000` (full) | alvo do proxy do Vite; sobrescreve o padrão do modo |

Os valores de desenvolvimento permitem executar sem configuração, mas o motor
registra um aviso ao iniciar quando `CONVERTER_INTERNAL_TOKEN` ou `JWT_SECRET`
continuam com o valor padrão. Gere segredos com `openssl rand -hex 32`.

---

## Testes

Os comandos abaixo são os que o repositório define. A quantidade de testes muda
com o código; a saída de cada comando é a referência.

```bash
# raiz: API + interface (npm test) e motor Python (test:py, com o venv disponível)
npm test
npm run test:py

# servidor MCP
npm run test:mcp

# motor Python (com o venv ativo ou usando .venv\Scripts\python)
cd services/converter && python -m pytest tests -q

# API NestJS
npm --prefix apps/api test                 # unitários
npm --prefix apps/api run test:e2e         # HTTP, com dependências em memória

# interface
npm --prefix apps/web test                 # Vitest + Testing Library
npm --prefix apps/web run typecheck
```

- Os PDFs de teste são **gerados** por
  `services/converter/tests/fixtures/generate_pdfs.py`.
- Os testes unitários de MiniCPM usam transporte fake. A homologação de OCR e
  layout reais exige Ollama e o modelo local; testes fake não a substituem.
- Stress contra o gabarito: `services/converter/scripts/stress_gabarito.py`
  pontua a conversão de cada PDF contra o `GABARITO.jsonl`. O corpus
  (`stress/pdfs`) é **local** e não faz parte do repositório (está no
  `.gitignore`); sem ele, o script não roda. Veja
  [docs/TESTING.md](docs/TESTING.md#stress-contra-o-corpus-dourado-3208-pdfs).

Estratégia e corpus em [docs/TESTING.md](docs/TESTING.md).

---

## Execução com Docker

A execução com containers roda inteiramente na sua máquina, sem publicação na
internet. Os passos, variáveis e checklist estão em
**[docs/DEPLOY.md](docs/DEPLOY.md)**. Há duas opções:

**1. Docker Compose (stack completa).** `infra/docker-compose.yml` sobe PostgreSQL,
Redis, MinIO, motor, worker Celery, API e interface. Só a interface publica uma
porta (`127.0.0.1:${WEB_PORT:-8080}`), e ela encaminha `/api/v1` para a API. Nenhum
outro serviço fica acessível pela rede.

**2. Standalone em um container.** Um processo FastAPI em `RUNTIME_MODE=standalone`
(imagem `services/converter/Dockerfile`) expõe `/api/v1` com SQLite e disco local.
Não há NestJS nem PostgreSQL. Adequado para uso individual.

As imagens são construídas a partir da raiz do repositório, com
`apps/api/Dockerfile`, `apps/web/Dockerfile` e `services/converter/Dockerfile`.

---

## Repositório e CI

O código-fonte está no GitHub (`vit-gusmao/Conversor-Generator`). O workflow
`.github/workflows/ci.yml` roda, a cada push e pull request na `main`, os jobs
`web`, `api`, `converter`, `desktop` (shell Electron, testes e build em Linux) e
`mcp`. O workflow `.github/workflows/desktop.yml` gera o pacote Windows
(`windows-latest`, em `workflow_dispatch` e em tags `v*`): roda o PyInstaller, o
smoke do backend e o electron-builder, e publica o artefato
`conversor-generator-windows-x64`.

O aplicativo não depende do GitHub para executar: a instalação e o uso são
feitos inteiramente na sua máquina, como descrito neste documento.

---

## Documentação

| Documento | Conteúdo |
| --- | --- |
| [docs/FLOW.md](docs/FLOW.md) | fluxo completo de uma conversão, do envio à exportação |
| [docs/STORAGE.md](docs/STORAGE.md) | onde ficam os dados em cada modo, formatos e tamanhos |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | backup, limpeza, logs e diagnóstico |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | referência completa de configuração |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | componentes, fronteiras de escrita e decisões |
| [docs/CONVERSION.md](docs/CONVERSION.md) | fases do motor, OCR, exportadores, limitações |
| [docs/AUDIT.md](docs/AUDIT.md) | eventos, cadeia de hash, proveniência, cobertura |
| [docs/DATABASE.md](docs/DATABASE.md) | tabelas, fronteira de escrita, migrações |
| [docs/API.md](docs/API.md) | contrato REST e SSE, códigos de erro |
| [docs/TESTING.md](docs/TESTING.md) | estratégia e corpus de testes |
| [docs/DEPLOY.md](docs/DEPLOY.md) | execução com containers na sua máquina (Docker Compose e standalone) |
| [docs/DESKTOP.md](docs/DESKTOP.md) | aplicativo Windows (Electron): supervisor, perfil, segurança do host, build e smoke |
| [docs/SOURCES_AND_AUTOMATION.md](docs/SOURCES_AND_AUTOMATION.md) | fontes por caminho, planilhas XLSX/CSV e agendamentos |
| [apps/api/README.md](apps/api/README.md) | API NestJS: configuração, rotas, Docker |
| [apps/web/README.md](apps/web/README.md) | interface: desenvolvimento, build, Docker |
| [apps/mcp/README.md](apps/mcp/README.md) | servidor MCP: transportes, ferramentas, configuração |
| [services/converter/README.md](services/converter/README.md) | motor Python: execução, CLI, migrações |
| [CHANGELOG.md](CHANGELOG.md) | histórico de versões |

---

## Licença

Projeto proprietário. Todos os direitos reservados.

Ponto de atenção: o **PyMuPDF é AGPL-3.0** (ou licença comercial da Artifex) e é dependência central do pipeline híbrido (plano 01). O produto é de uso local do dono; qualquer distribuição do instalador exige decisão de licenciamento. Veja [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
