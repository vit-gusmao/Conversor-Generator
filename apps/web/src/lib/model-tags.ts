/**
 * Tag validation shared with the engine validators (plano 01 D1 / plano 05 D1):
 * `glm-ocr*` and `gemma*` are rejected for OCR; `qwen3.5:4b` and
 * `nomic-embed-text` are rejected for the assistant.
 */

export function isDeprecatedOcrModel(model: string | null | undefined): boolean {
  const value = (model || '').trim().toLowerCase();
  return value.startsWith('glm-ocr') || value.startsWith('gemma');
}

export function isDeprecatedAssistantModel(model: string | null | undefined): boolean {
  const value = (model || '').trim().toLowerCase();
  return value === 'qwen3.5:4b' || value === 'nomic-embed-text';
}

/** Namespace-exact tag comparison (plano 01/P1-T10). */
export function modelTagMatches(
  installed: string | null | undefined,
  wanted: string | null | undefined,
): boolean {
  const normalize = (name: string | null | undefined): string => {
    const cleaned = (name || '').trim().toLowerCase();
    if (!cleaned) return '';
    const slash = cleaned.lastIndexOf('/');
    const namespace = slash >= 0 ? cleaned.slice(0, slash) : '';
    let last = slash >= 0 ? cleaned.slice(slash + 1) : cleaned;
    if (!last.includes(':')) last = `${last}:latest`;
    return namespace ? `${namespace}/${last}` : last;
  };
  const current = normalize(installed);
  return Boolean(current) && current === normalize(wanted);
}
