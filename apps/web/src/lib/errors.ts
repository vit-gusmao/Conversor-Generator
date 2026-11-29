import { ApiError, isApiError } from '@/lib/api';

const CODE_MESSAGES: Record<string, string> = {
  INVALID_FILE: 'O arquivo enviado não é um PDF válido ou está corrompido.',
  FILE_TOO_LARGE: 'O arquivo excede o tamanho máximo permitido.',
  TOO_MANY_PAGES: 'O PDF excede o número máximo de páginas permitido.',
  UNAUTHENTICATED: 'Sua sessão expirou. Recarregue a página para continuar.',
  FORBIDDEN: 'Você não tem permissão para acessar esta conversão.',
  NOT_FOUND: 'Não encontramos o recurso solicitado.',
  ALREADY_TERMINAL: 'Esta conversão já foi finalizada e não pode ser alterada.',
  IDEMPOTENT_REPLAY: 'Este upload já foi processado anteriormente.',
  VALIDATION_ERROR: 'Alguns dados enviados são inválidos.',
  RATE_LIMITED: 'Muitas requisições. Aguarde um instante e tente novamente.',
  QUEUE_FULL: 'A fila de conversões do servidor está cheia. Tente novamente em instantes.',
  STORAGE_UNAVAILABLE: 'O servidor está sem espaço para receber novos arquivos.',
  INTERNAL: 'A API encontrou um erro interno. Tente novamente.',
  CONVERTER_UNAVAILABLE: 'O motor de conversão está indisponível no momento.',
  NETWORK_ERROR: 'Não foi possível contatar a API. Verifique sua conexão e tente novamente.',
  INVALID_RESPONSE: 'A API respondeu com um formato inesperado.',
  REVISION_CONFLICT:
    'Esta agenda foi alterada em outra aba ou sessão. Recarregue a versão mais recente e reaplique suas mudanças.',
  SCHEDULE_NOT_FOUND: 'Esta agenda não existe mais ou pertence a outra sessão.',
  RUN_NOT_FOUND: 'Esta execução não existe mais ou pertence a outra sessão.',
  SOURCE_NOT_FOUND: 'A fonte desta agenda não existe mais. Escolha outra fonte.',
  SOURCE_DISABLED: 'A fonte desta agenda está desativada. Reative-a para executar.',
  // P6-D2/D7: códigos novos dos planos 01-05 e do plano 06.
  ALREADY_ACTIVE: 'A conversão já está em andamento.',
  CONVERSION_BUSY: 'Já existe uma execução em andamento para esta conversão.',
  OCR_MODEL_MISSING: 'O modelo de OCR não está instalado. Execute `ollama pull openbmb/minicpm-ocr1.0:f16`.',
  OCR_MODEL_DEPRECATED: 'Este modelo de OCR foi descontinuado. Use `openbmb/minicpm-ocr1.0:f16`.',
  LAYOUT_MODEL_MISSING: 'O modelo de layout não está instalado. Use `pdf2x models install-layout`.',
  OCR_SERVICE_UNAVAILABLE: 'O serviço de OCR (Ollama) está indisponível. Inicie-o e tente novamente.',
  ASSISTANT_MODEL_DEPRECATED: 'Este modelo do assistente foi descontinuado. Use `qwen3.5:9b-q4_K_M`.',
  OUTPUT_ROOT_NOT_WRITABLE: 'A pasta de saída não tem permissão de escrita concedida.',
  RULE_IN_PAST: 'Não é possível agendar no passado. Escolha um horário futuro.',
  BUNDLE_TOO_LARGE: 'O pacote excede o limite de tamanho suportado.',
  BUNDLE_BUSY: 'Já existe um pacote em geração. Aguarde a conclusão.',
  BUNDLE_EMPTY: 'Nenhum dos itens selecionados pode ser incluído no pacote.',
  UNKNOWN_EXPORT_OPTION: 'Opção de exportação desconhecida.',
  ARTIFACT_QUARANTINED: 'O artefato foi reprovado na auditoria e não pode ser baixado.',
  ARTIFACT_HASH_MISMATCH: 'O arquivo não corresponde ao hash registrado na auditoria.',
  NOT_READY: 'O resultado ainda não está disponível.',
  NO_FIELDS_DETECTED: 'Nenhum campo rotulado/valor foi detectado neste documento.',
  UNSUPPORTED_FORMAT: 'Formato de exportação não suportado.',
  TEXT_PLAN_MISSING: 'O plano textual desta execução não está disponível.',
};

/** A user-facing pt-BR message for any thrown value. */
export function explainError(error: unknown): string {
  if (isApiError(error)) {
    const mapped = CODE_MESSAGES[error.code];
    if (mapped) return mapped;
    return error.message || 'A requisição falhou.';
  }
  if (error instanceof Error && error.message) return error.message;
  return 'Ocorreu um erro inesperado.';
}

export function isRetryable(error: unknown): boolean {
  if (!isApiError(error)) return false;
  return error.status === 0 || error.status >= 500 || error.code === 'RATE_LIMITED';
}

export function apiErrorDetails(error: unknown): { code: string; message: string; details: unknown } | null {
  if (!(error instanceof ApiError)) return null;
  return { code: error.code, message: error.message, details: error.details };
}
