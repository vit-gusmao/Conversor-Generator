# O motor de conversão

Este documento descreve o que acontece entre o upload e o `.xlsx`, fase por
fase, com o módulo responsável e o critério de qualidade aplicado.

Para o caminho em tempo de execução (fila, etapas e eventos), veja
[FLOW.md](FLOW.md). Para onde cada artefato é gravado, veja
[STORAGE.md](STORAGE.md).

## Fase 01 — Receber e validar

`engine/inspector/pdf_inspector.py`

- assinatura `%PDF-` com tolerância a lixo inicial: o cabeçalho precisa começar
  até o deslocamento 512 (`_looks_like_pdf` no motor). A validação da API
  (gateway) procura `%PDF-` nos primeiros 1024 bytes e aceita o mesmo deslocamento
  máximo de 512. Um arquivo com assinatura de imagem no início é classificado
  como imagem, mesmo que contenha `%PDF-` depois;
- abertura por parser (`pypdf`), contagem de páginas;
- criptografia: tenta senha de usuário vazia; se falhar, `ENCRYPTED_PDF`;
- tamanho e número de páginas contra os limites configurados;
- conteúdo ativo **detectado e ignorado**: JavaScript, `/Launch`,
  `/OpenAction`, arquivos embutidos, XFA;
- formulários AcroForm: nomes internos + rótulo visual + geometria.

Nada do PDF é executado. O relatório de validação acompanha a tarefa e é
mostrado na interface.

## Fase 02 — Inspecionar páginas e regiões

`engine/hybrid/page_processor.py`, `engine/extraction/native_text.py` e
`engine/layout/regions.py` trabalham por página. `/Rotate` é aplicado à cópia de
trabalho antes da leitura. A classificação continua registrando fonte textual,
caracteres, imagens e cobertura por página.

## Fase 03 — Extrair texto nativo

Cada página é lida pelo pdfplumber e PyMuPDF. As palavras são reconciliadas em
coordenadas de pontos, mantendo origem, fonte e indícios de glifos inválidos.
Essa camada serve para comparar e posicionar o OCR; texto nativo bom não elimina
a leitura visual.

## Fase 04 — OCR híbrido obrigatório

`engine/hybrid/page_processor.py` executa em **toda página PDF**: leitura nativa
dupla, render PyMuPDF, extração de imagens embutidas, detecção PP-DocLayoutV3,
planejamento de regiões/tiles, OCR MiniCPM e fusão por região. A configuração
`ocr.enabled=false` ou `OCR_VLM_ENABLED=false` falha explicitamente com
`HYBRID_REQUIRED`; ausência de PyMuPDF, layout, Ollama ou MiniCPM também falha
com código específico. Não há fallback silencioso para Tesseract/RapidOCR.

O MiniCPM recebe PNGs por `/api/chat` em `OCR_VLM_HOST:OCR_VLM_PORT`; os prompts
são `Text Recognition:`, `Table Recognition:` e `Formula Recognition:`. O OCR
inclui regiões com texto nativo e imagens embutidas. O alinhador ancora palavras
casadas na geometria nativa e a fusão registra `agree`, `mixed`, `ocr_only` e
outras decisões na auditoria.

O layout usa ONNX Runtime quando disponível. Se a versão Python não tiver um
wheel compatível, `LAYOUT_BACKEND=auto` tenta Transformers + PyTorch; esse
backend precisa do extra `layout-dev` (Transformers, PyTorch e torchvision) e
pode ser CPU-only e mais lento. Em ambos os casos o diretório do modelo
PP-DocLayoutV3 precisa passar pela validação de manifesto. Em máquina com GPU,
Ollama decide o offload do MiniCPM; confirme o processador real com `ollama ps`.
O Python 3.15 não tem wheel compatível de ONNX Runtime nesta configuração, então
`auto` usa Transformers quando o extra `layout-dev` está instalado. A exportação
ONNX do checkpoint oficial e o checker de paridade foram executados em fixtures:
20/20 imagens tiveram labels e ordem correspondentes, com IoU médio de
0,984963. O runtime ONNX também passou inferência sintética congelada. O arquivo
de modelo continua externo ao bundle Web: prepare-o e instale-o pelo CLI antes
de converter PDFs.

O modelo MiniCPM deve estar instalado (`ollama pull
openbmb/minicpm-ocr1.0:f16`). Instale os arquivos preparados do layout com
`pdf2x models install-layout --from-dir <pasta-do-modelo>`. O preflight barra a
conversão quando qualquer dependência estiver ausente. O coordenador serializa
OCR e assistente quando ambos usam o mesmo processo do conversor. Cada chamada
envia `keep_alive=0` e descarrega o modelo após a resposta. Se API e worker
forem processos distintos, configure `OLLAMA_MAX_LOADED_MODELS=1` no processo
do Ollama para impor o limite global de modelos residentes.

### Grid que é formulário, não tabela

Um bloco de texto em colunas com vários `Rótulo:` dentro das células não vira
tabela: a extração de campos nunca veria essas linhas (elas estariam "dentro de
uma tabela") e o formulário inteiro viraria uma célula falsa. O teste é direto —
duas células com dois ou mais marcadores de rótulo reprovam o candidato — e o
texto segue para campos/aba `Texto`.

### Linhas idênticas repetidas

O mesmo documento digitalizado em duas páginas (uma nativa, uma raster) gerava
a mesma entidade três vezes. Linhas **idênticas em todas as colunas** nas abas
de registro são colapsadas e o fato é registrado (`DUPLICATE_ROWS_REMOVED`);
tabelas nunca passam por essa regra, porque itens repetidos são legítimos.

### Tabelas quando a geometria não serve

`engine/tables/text_pattern.py` reconstrói a tabela **pelo texto**, sem
coordenadas: uma linha de cabeçalho com ≥3 rótulos conhecidos (`Item`,
`Descrição`, `Qtd`, `Preço`, `Total`) seguida de ≥2 linhas que terminam em
números. Só entra quando nenhum detector geométrico produz candidato (scan
desfocado, banda de tinta única) e cada linha mantém sua própria caixa como
proveniência. Valores não são reescritos: só as fronteiras de célula são
inferidas.

### MiniCPM-OCR e layout

`engine/ocr/minicpm.py` envia PNGs ao Ollama por `/api/chat`. A execução do VLM
fica local; o uso de GPU depende do offload decidido pelo Ollama e deve ser
confirmado com `ollama ps`. O detector PP-DocLayoutV3 usa ONNX Runtime quando
disponível; o fallback Transformers pode executar em CPU. Não há benchmark de
desempenho declarado aqui sem homologação reproduzível.

### PDFs só de imagens

A decisão é por página, não por documento:

| Situação | Resultado |
| --- | --- |
| OCR híbrido ou layout indisponível | falha explícita com `OCR_MODEL_MISSING`, `LAYOUT_MODEL_MISSING` ou `OCR_SERVICE_UNAVAILABLE` |
| documento misto (página nativa + página escaneada) | `completed_with_warnings` / `partial` |
| página sem texto em documento misto | `status="partial"`, `text_source="none"` |

Issues registradas: `OCR_UNAVAILABLE`, `IMAGE_REGION_NOT_RECOGNIZED`,
`PAGE_WITHOUT_TEXT` e a checagem `unrecognized_regions`. A imagem é usada
apenas como fonte temporária de leitura; o XLSX continua sem qualquer mídia.

Páginas nativas também passam pelo OCR visual por regiões; o resultado é
comparado com as duas leituras nativas e cada decisão de fusão fica auditada.

## Fase 05 — Compreender o layout

`engine/layout/blocks.py`, `reading_order.py`

- palavras → linhas (proximidade vertical + sobreposição);
- linhas → blocos (espaçamento, alinhamento horizontal, mudança de tamanho de
  fonte);
- ordem de leitura por **XY-cut recursivo**: detecta rios de espaço, separa
  colunas visuais, ordena da esquerda para a direita.

Coluna visual ≠ coluna semântica. A primeira serve à leitura; a segunda nasce
dos campos e tabelas.

## Fase 06 — Detectar campos e valores

`engine/fields/*`

Quatro passagens, nesta ordem de confiança:

| Passagem | Entrada | Resultado |
| --- | --- | --- |
| 1 | `Nome: Fulano Exemplo` (um ou vários pares por linha) | coluna `Nome` |
| 2 | `Nome:` e o valor na linha seguinte (inclusive multilinha) | coluna `Nome` |
| 3 | duas colunas geométricas, sem separador | par rótulo/valor |
| 4 | campos AcroForm | valor direto + rótulo visual |

Heurísticas usadas: separador (`:`/`=`), transição de fonte (negrito), gap
horizontal, alinhamento consistente, forma do rótulo (1–8 palavras, sem
dígitos), conectores (`de`, `da`, `do`).

Valores multilinha permanecem em **uma célula**: `Endereço: Avenida Principal,`
+ `número 250, bloco B,` + `apartamento 301`.

Agrupamento em registros (`record_grouper.py`): salto vertical anormal, mudança
de seção e título intermediário quebram o registro, e a **repetição do rótulo
que abriu o registro** indica reinício (`Nome, Cargo, Nome, Cargo` →
`Funcionário 1 / Funcionário 2` gera duas linhas, não quatro colunas). Um rótulo
que apenas repete dentro do mesmo registro (`Telefone` duas vezes) **não** o
quebra: os dois valores seguem juntos e viram `Telefone` e `Telefone (2)`.

## Fase 07 — Reconstruir tabelas

`engine/tables/*`

- **lattice** (bordas): `pdfplumber` com `lines` + fallback próprio que une
  arestas, calcula interseções e monta a grade;
- **stream** (sem bordas): cada linha é dividida em segmentos por gaps largos;
  segmentos são agrupados em colunas por sobreposição/alinhamento — funciona
  para texto à esquerda e números à direita;
- **híbrido**: réguas horizontais reais definem linhas, alinhamento define
  colunas;
- **Docling** (opcional): estrutura apenas; os caracteres continuam vindo do
  texto nativo/OCR.

Pós-processamento: cabeçalho por sinal numérico ou negrito, células mescladas,
linhas de continuação (não criar um funcionário chamado `Dados`), linhas de
total (`summary`), tabela transposta (duas colunas de rótulos → um registro).

O sinal de "documento de formulário" no algoritmo `stream` é a **proporção** de
linhas com rótulo (`Nome:`), não a existência de uma: uma tabela com uma linha
`Total:` continua sendo tabela. As mesclagens são detectadas na grade final
(depois dos recortes de borda) e ficam como **metadado** da tabela — o XLSX é
sempre normalizado, uma informação por célula.

## Fase 08 — Validar candidatos

`engine/tables/table_builder.py` + `engine/validation/*`

Cada candidato recebe pontuação por cobertura de texto, densidade, tamanho e
estratégia. Sobreposição é resolvida por IoU/containment: o melhor fica, os
outros viram **alternativas registradas** na auditoria (nunca são descartados em
silêncio).

## Fase 09 — Normalizar

`engine/normalization/normalizer.py`

Locale inferido do documento (separador decimal, milhar, ordem de data).
Tipos: texto, inteiro, decimal, moeda, data, percentual, competência,
identificador, código, booleano, vazio.

- moeda com `Decimal`; o **símbolo do documento é preservado** (`R$`, `US$`,
  `€`, `£`) tanto na exibição quanto no formato da célula;
- separador decidido **por valor**, não pelo locale do documento: um mesmo PDF
  pode imprimir preços com ponto (`308.36`) e um campo de valor com vírgula
  (`R$ 153,18`). Confiar só no locale transformava `153,18` em `15318`. Regra
  para um único separador (`,` ou `.`) entre dois grupos:
  - parte final com 1 ou 2 dígitos → decimal (`308.36`, `153,18`);
  - parte final com mais de 3 dígitos → decimal (`0,0125`);
  - parte final com exatamente 3 dígitos → ambíguo (`1,234`): o locale do
    documento decide;
  - mais de um separador com parte final de 1 ou 2 dígitos → o último é decimal
    (`6,706,36` → `6706.36`); com parte final de 3 dígitos, é separador de milhar
    (`1.234.567`);
- números com mais de **15 dígitos significativos** ficam como texto (`@`):
  o Excel arredonda acima disso, e a célula deixaria de corresponder ao plano
  (o artefato era reprovado na própria auditoria);
- quando o cabeçalho indica valor (`Salário`, `Total`, `Valor`) e a célula traz
  apenas o número, o valor é tratado como moeda mesmo sem símbolo;
- identificadores (CPF, CNPJ, CEP, matrícula, telefone) sempre texto;
- zeros à esquerda preservados (`001245`);
- `(350,00)` contábil → negativo;
- datas ambíguas (dia e mês ≤ 12) são aceitas com confiança menor e a
  suposição de ordem (`dmy`/`mdy`) fica registrada na transformação;
- texto iniciado por `=` permanece dado, nunca fórmula (garantido na escrita);
- caracteres de controle que o XLSX não aceita são substituídos por `U+FFFD` e
  registrados (`ILLEGAL_CHARACTERS_REPLACED`), em vez de abortar a geração;
- a aba `Texto` guarda texto **literal**: um parágrafo composto só de dígitos
  não vira número;
- o valor original acompanha o normalizado em toda célula.

## Fase 10 — Conciliar páginas

`engine/reconciliation/merger.py`

Tabelas continuadas são unificadas quando há evidência combinada: mesma
quantidade de colunas, cabeçalhos compatíveis, tipos compatíveis, geometria
próxima, páginas adjacentes. Cabeçalho repetido é descartado. Sem evidência
suficiente, as tabelas ficam separadas — unir errado é pior que duas abas.
A primeira linha da página seguinte só é descartada quando **repete o
cabeçalho**; uma linha de dados que por acaso coincide com a última da página
anterior é preservada.

Registros duplicados (mesma página, mesma assinatura, bbox sobreposto) são
removidos e o fato é registrado.

### Detecção de tabelas em nível de página

Tabelas são estruturas da página, não de um bloco de layout: um bloco
intermediário pode cortar a tabela ao meio (cabeçalho num bloco, itens em
outro, totais num terceiro). Por isso o detector `stream` roda sobre **todos os
tokens da página** e ele mesmo separa regiões:

- faixas verticais separam tabelas diferentes (vão maior que ~2 linhas);
- uma **régua desenhada** dentro do vão mantém as duas partes unidas — o layout
  "itens acima, totais abaixo" tem exatamente esse formato;
- grades montadas a partir da **moldura da página** (retângulo de fundo maior
  que a página, comum em PDFs gerados de HTML) são descartadas: células com
  altura de dezenas de pontos são moldura, não tabela;
- prosa em duas colunas visuais (bloco de endereço, artigo) não é tabela: sem
  coluna numérica e com células longas, o texto segue para campos/aba `Texto`.

Uma linha só é fundida na anterior como continuação quando tem **um único valor**
alinhado sob uma coluna que não é a primeira (`Analista de` / `Dados`). Uma linha
com dois ou mais valores é um registro próprio — é o que impede `Subtotal`,
`Total` e `Amount due` de virarem uma linha só.

### Regra de não-perda por linha

Um bloco de texto pode conter, ao mesmo tempo, um campo usado e linhas que não
viraram célula. O consumo é decidido **linha a linha**, comparando coordenadas
com as caixas das células já preenchidas: as linhas não usadas vão para a aba
`Texto` em vez de desaparecerem com o bloco. Isso evita tanto a perda silenciosa
quanto a duplicação do que já foi estruturado.

## Fase 11 — Montar o workbook

`engine/structure/resolver.py`

- campos → colunas (ordem de primeira aparição, cabeçalhos dinâmicos);
- rótulos repetidos → `Telefone 1`, `Telefone 2`;
- registros → linhas; tabelas independentes → abas; tabela transposta →
  registro;
- texto livre → aba `Texto` (`Texto`, `Seção`, `Página`);
- conteúdo sem estrutura → aba `Não classificado`;
- **aba consolidada** `Todos os dados`: quando existem duas ou mais abas
  estruturais (registros/tabelas), uma aba extra repete cada linha com a
  **união de todas as colunas** e duas colunas de origem (`Aba`, `Página`).
  É uma cópia do plano — nunca uma nova extração —, então não pode divergir
  das abas originais; o download continua sendo **um único `.xlsx`**;
- limites do Excel (`_apply_excel_limits`, em `resolver.py`): uma aba com mais de
  1.048.575 linhas é dividida em abas `<nome> 1`, `<nome> 2` etc.; colunas acima de
  16.384 **não são exportadas**: o excedente é registrado como aviso
  (`SHEET_COLUMNS_EXCEEDED`), com a quantidade de colunas descartadas. Valores de
  célula acima do limite de caracteres são tratados na fase 12.

## Fase 12 — Gerar o XLSX

`engine/excel/writer.py`

Cabeçalho estilizado, congelamento, autofiltro, larguras, formatos numéricos.
Identificadores com formato `@`. Nenhuma imagem. Texto acima de 32.767
caracteres é **truncado na célula**, e a referência da célula é registrada no
resultado do writer. No gate de publicação esse caso é aviso: o download continua
liberado, com a informação (fase 16 e "Gate de publicação"). Colunas excedentes
não são escritas (fase 11).

## Fase 13 — Auditar o arquivo

`engine/excel/auditor.py`

Reabre o pacote e verifica: ZIP íntegro, partes obrigatórias, **zero**
`xl/media/`, zero relacionamento de imagem, zero objeto de imagem, zero
fórmula, abas e valores idênticos ao plano.

## Fase 14 — Publicar

XLSX e manifesto comprimido vão para o storage; o banco guarda o mapa completo
de células e evidências. O download só é liberado após a auditoria passar.

## Fase 15 — (Opcional) Formulários interativos

Campos AcroForm fornecem valor + geometria; o rótulo visual é recuperado pela
posição do widget, evitando nomes internos como `TextField12`.

## Fase 16 — Falhar bem

`ConversionError` carrega código, mensagem, retryability e detalhe. Os códigos
terminais: `INVALID_FILE`, `ENCRYPTED_PDF`, `NO_CONTENT`, `INTERNAL_ERROR`,
`CANCELLED`. Uma página com problema não derruba o documento: ela é marcada
`failed` e o restante continua.

## Escada de fallback (com limite)

```
extração nativa
   └─ cobertura < 100% ou qualidade baixa
        └─ OCR de página
             └─ Docling (se instalado)
                  └─ preservação textual + issue
```

O OCR é chamado por região com timeout `OCR_VLM_TIMEOUT_SECONDS`. O valor
`CONVERTER_TASK_TIMEOUT_SECONDS=0` desativa o prazo global por documento; não
desativa o timeout por chamada.

## Exportadores TXT e CSV

O mesmo IR alimenta todos os artefatos de uma execução: o OCR roda uma vez e
`text_plan.json.gz` guarda os segmentos textuais por página.

**TXT** (`exports/text_plan.py`, `exports/text_writer.py`)

- ordem de leitura por blocos; tabelas renderizadas como linhas separadas por
  tabulação e nunca duplicadas com o bloco que as originou;
- UTF-8 sem BOM e LF por padrão; CRLF e marcador `--- Página N ---` são opções;
- form feed (`\f`) separa páginas; offsets em pontos de código Unicode;
- página falha não vira página branca: aparece no manifesto como falha;
- nenhum título, resumo ou texto de modelo é inserido no arquivo.

**CSV** (`exports/csv_writer.py`)

- uma tabela selecionada → `.csv`; várias → `.zip` com um CSV por tabela e
  `manifest.json`; nenhuma tabela confiável → `NO_TABLES_FOUND` (ofereça TXT);
- perfis `interoperable` (UTF-8, vírgula, CRLF) e `excel_br` (BOM, ponto e
  vírgula);
- `formula_policy=safe` prefixa apóstrofo em campos textuais que começariam com
  `=`, `+`, `-`, `@` ou caractere de controle, sem alterar números negativos;
- o CSV não promete tipos do XLSX; zeros iniciais podem ser reinterpretados
  pelo Excel, e o manifesto explica;
- `value_mode=original` (padrão) grava o valor como o documento o apresentou.
  `value_mode=canonical` normaliza só números inequívocos: `1.234,56` vira
  `1234.56`, e `1.234` (milhar) vira `1234`. Um único ponto com parte final
  curta, como `3.14`, é o separador decimal e fica como está. Identificadores
  com zero à esquerda (`00123`) e texto livre nunca mudam;

## Imagens → TXT

`ingestion/image_input.py` detecta a assinatura real (não a extensão), decodifica
com Pillow, aplica EXIF **uma vez**, compõe transparência em branco e converte
para RGB. TIFF/GIF multipágina produzem um quadro por página, com limite de
500 quadros, 40 MP por quadro e 200 MP por job (configuráveis).

`ingestion/image_pipeline.py` usa o mesmo pré-processamento, motores de OCR e
layout do PDF. Sem motor de OCR a execução falha com `OCR_UNAVAILABLE`; com OCR
e nenhum texto acima da confiança, falha com `NO_TEXT_RECOVERED`. Nunca há
“conversão concluída” com arquivo vazio.

## Gate de publicação

`engine/validation/publication.py` separa falhas fatais de avisos:

- **fatal**: ZIP corrompido, partes obrigatórias ausentes, mídia incorporada,
  fórmula, aba/célula divergente do plano, limite do formato excedido;
- **aviso**: cobertura parcial, página sem texto, truncamento de célula.

Falha fatal → `publication_status=quarantined`, `status=failed` e download
bloqueado nas duas APIs. Aviso permite download informado. O manifesto registra
a versão da política e as regras acionadas.

## Documentos grandes: sem teto de páginas

O fluxo padrão processa **todas** as páginas. Não existe `PAGES_NOT_PROCESSED`:
uma página tentada tem desfecho persistido (sucesso, aviso ou falha) e o total
planejado é sempre o total real.

- `Settings.max_pages()` devolve `None` (sem teto) enquanto
  `LARGE_DOCUMENT_PIPELINE_ENABLED=true`. Um `CONVERTER_MAX_PAGES`/
  `UPLOAD_MAX_PAGES` antigo **não** trunca nem recusa o documento; no máximo gera aviso no inspetor.
- Requisições que tentem impor teto (`max_pages`) são recusadas com
  `INVALID_OPTION`.
- Cada página recebe um checkpoint. Se o worker morrer no meio e a unidade for
  reentregue (modo `inline`, tentativa maior que 1), as páginas já extraídas são
  retomadas sem repetir OCR; o que não tem checkpoint é reprocessado. No modo
  Celery não há retomada: veja [Limitações do modo Celery](DEPLOY.md#limitações-do-modo-celery).
- O armazenamento dos artefatos desta execução (`runs/<run_id>/output.xlsx`,
  `runs/<run_id>/audit.json.gz`) está descrito em [STORAGE.md](STORAGE.md).
- Falha permanente em uma página com conteúdo útil mantém o resultado como
  parcial (`completed_with_warnings`), com a lista de páginas falhas e downloads
  identificados como parciais. Zero conteúdo útil é `failed`.
- O TXT não recebe texto inventado para preencher páginas falhas: a ordem de
  leitura e os separadores continuam os mesmos.


## Formatos de saída (plano 02)

| Formato | Arquivo | Conteúdo |
|---|---|---|
| `txt` | `<doc>.txt` | Texto corrido por página |
| `fields_xlsx` | `<doc>_campos.xlsx` | Planilha de campos: aba "Campos" (1 linha por registro, colunas = rótulos), "Campos (detalhe)", "Texto" |
| `fields_csv` | `<doc>_campos.csv` | Aba "Campos" em CSV (perfil `excel_br` por padrão; `interoperable` opcional; `layout=long` exporta o detalhe) |
| `xlsx` | `<doc>.xlsx` | Excel completo (workbook do resolver) |
| `csv` | `<doc>.csv` / `<doc>_tabelas.zip` | Tabelas |

### Regras de detecção de pares rótulo/valor (D6)

- Separadores: `:`, `=`, traço cercado de espaços (` - `, ` – `, ` — `),
  leader pontilhado (`Nome.........: José`), lacuna de tabulação, rótulo em
  negrito sem separador e checkbox `( X ) Opção`.
- Negativos: `10 - 20` e `2020 - 2021` são intervalos, não pares.
- Rótulos conhecidos brasileiros (Nome, CPF, CNPJ, RG, CEP, Telefone,
  Vencimento…) aumentam a confiança (`reason_codes: known_label`).
- "Nome: José da Silva" vira a coluna **Nome** com a célula **José da Silva**
  no `.xlsx` e no `.csv` de campos.
- CPF/CNPJ/CEP/telefone sempre texto (zeros à esquerda preservados); fórmulas
  (`=SOMA…`) neutralizadas; valores acima de 32.767 caracteres truncados com
  o aviso `FIELD_VALUE_TRUNCATED`; sem campos, os arquivos saem com o aviso
  `NO_FIELDS_DETECTED`.
- Opção desconhecida em `POST /exports` → 400 `UNKNOWN_EXPORT_OPTION`.
