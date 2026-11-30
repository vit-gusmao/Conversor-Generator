import { z } from 'zod';

export const CHAT_ATTACHMENT_STATUSES = ['uploading', 'converting', 'ready', 'failed'] as const;
export const CHAT_ATTACHMENT_KINDS = ['pdf', 'image', 'text', 'spreadsheet'] as const;

export const ChatAttachmentSchema = z.object({
  attachment_id: z.string().min(1), filename: z.string(), mime_type: z.string(),
  size_bytes: z.number().int().nonnegative(), kind: z.enum(CHAT_ATTACHMENT_KINDS),
  status: z.enum(CHAT_ATTACHMENT_STATUSES), conversion_id: z.string().nullable(), error_code: z.string().nullable(),
}).passthrough();
export const ChatAttachmentListSchema = z.object({ items: z.array(ChatAttachmentSchema) }).strict();
export const ChatDocumentsSchema = z.object({ items: z.array(z.object({
  document_id: z.string().nullable(), conversion_id: z.string().nullable(), run_id: z.string().nullable(),
  attachment_id: z.string().nullable(), source: z.enum(['attachment', 'selected', 'collection']),
  label: z.string().nullable(), added_at: z.string(),
}).passthrough()) }).strict();
export const ReplaceChatDocumentsSchema = z.object({ documents: z.array(z.object({ conversion_id: z.string().min(1) })) }).strict();
export const AssistantStatusSchema = z.object({
  enabled: z.boolean(), model: z.string(), available: z.boolean(), loaded: z.boolean().optional(),
  capabilities: z.record(z.string(), z.unknown()).optional(), context_tokens: z.number().int().positive().optional(),
  gpu_layers: z.number().int().min(0).max(128).nullable().optional(),
  batch_size: z.number().int().min(1).max(2048).nullable().optional(),
  coordinator: z.record(z.string(), z.unknown()).optional(),
}).passthrough();

export type ChatAttachment = z.infer<typeof ChatAttachmentSchema>;
export type ChatDocument = z.infer<typeof ChatDocumentsSchema>['items'][number];
export type AssistantStatus = z.infer<typeof AssistantStatusSchema>;
