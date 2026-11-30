# Licenças de terceiros

Componentes de terceiros usados pelo pipeline híbrido obrigatório (plano 01)
e pelos demais módulos do produto local.

| Componente | Licença | Uso | Observação |
|---|---|---|---|
| PyMuPDF (`pymupdf`/`fitz`) | **AGPL-3.0** (ou licença comercial da Artifex) | Renderização de páginas e recortes em PNG, extração de imagens embutidas e palavras com coordenadas | O uso foi pedido explicitamente pelo dono do produto para o pipeline híbrido obrigatório (plano 01/D4-D5). **Este produto NÃO é distribuído**: roda localmente na máquina do usuário, o que mantém o uso dentro dos termos AGPL de uso interno. Redistribuição do executável empacotado exige rever a licença (comercial da Artifex ou conformidade AGPL com oferta do código-fonte). NÃO REMOVER esta nota. |
| PP-DocLayoutV3 (`PaddlePaddle/PP-DocLayoutV3_safetensors`) | Apache-2.0 | Detector de layout (blocos, tabelas, fórmulas, figuras) | Pesos baixados sob demanda para `{data_dir}/models/layout/pp-doclayoutv3`; nunca embarcam no instalador. |
| MiniCPM-OCR (`openbmb/minicpm-ocr1.0:f16`) | Apache-2.0 | OCR visual por região via Ollama | Modelo instalado pelo usuário com `ollama pull`; nunca distribuído. |
| qwen3.5:9b-q4_K_M | Apache-2.0 | Assistente local (sem RAG, plano 05) | Modelo instalado pelo usuário com `ollama pull`. |
| onnxruntime | MIT | Backend do detector de layout no produto | Quando disponível para o Python em uso (sem wheels para 3.15; o fallback transformers/torch cobre — ver `LAYOUT_BACKEND`). |
| rapidfuzz | MIT | Alinhamento OCR ↔ texto nativo (similaridade e DP) | — |
| transformers / torch (extra `layout-dev`) | Apache-2.0 / BSD-3 | Backend alternativo de layout e export ONNX (desenvolvimento) | Ficam FORA do instalador (`excludes` do PyInstaller). |
| pdfplumber | MIT | Camada nativa pdfplumber (palavras, fontes, visibilidade) | — |
| pypdf / pypdfium2* | BSD-3 / Apache-2.0 | Manipulação de páginas e derotação (`_work_copy`) | *pypdfium2 sai do caminho de OCR no plano 01; se nenhum uso restar, é removido do `pyproject.toml`. |
| openpyxl | MIT | Escrita XLSX (workbook e planilhas de campos) | — |
| FastAPI / uvicorn / SQLAlchemy / pydantic | MIT/BSD | API e persistência | — |
| Pillow | MIT-CMU | Decodificação de imagens, redimensionamento Lanczos | — |
| OpenCV (`opencv-python-headless`) | Apache-2.0 | Pré-processamento de imagem para OCR (deskew, orientação) | — |
| pytesseract / Tesseract OCR | Apache-2.0 / Apache-2.0 | Adapter legado; não é fallback do pipeline público híbrido de PDF | Instalação manual do binário; nunca distribuído. |
| Alembic | MIT | Migrações em série do banco local | — |
| React / Vite / Tailwind / Radix / TanStack Query | MIT | Interface web | — |
| Electron / electron-builder | MIT | Shell desktop | — |
| NestJS / Prisma | MIT | Gateway (modo full) | — |

## Notas

1. **PyMuPDF (AGPL)**: a dependência é central no pipeline híbrido. O produto
   é de uso local do dono; qualquer distribuição do instalador exige decisão
   de licenciamento (AGPL estrito com oferta de fonte, ou compra de licença
   comercial da Artifex Software). Documentado também no README e CHANGELOG
   (plano 01/D16).
2. Modelos de IA (PP-DocLayoutV3, MiniCPM-OCR, qwen3.5) são baixados pelo
   usuário final para a própria máquina e permanecem fora do repositório e do
   instalador.
