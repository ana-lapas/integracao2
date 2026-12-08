export type SyncStatus = 'PENDENTE_ENVIO' | 'ENVIANDO' | 'SINCRONIZADO' | 'ERRO' | 'AGUARDANDO_CONFIRMACAO';

/** Valores monetários chegam como número (Decimal → JSON) ou string; formatar com toNumber. */
export type Money = number | string | null;

export interface OrderStudent { uid: string; first_name: string | null; last_name: string | null; }
export interface OrderShowcase { grade: string | null; parent_grade: string | null; cycle: string | null; display_name: string | null; }
export interface OrderLine {
  uid: string; quantity: number; selling_price: Money; line_total: Money; status: string | null;
  product: { uid: string; title: string; product_class: string | null } | null;
}
/** groups[]: 1 aluno (enrollment.student) + seus produtos (lines) */
export interface OrderGroup {
  uid: string;
  enrollment: { student: OrderStudent | null; showcase: OrderShowcase | null } | null;
  lines: OrderLine[];
}
/** payments[]: dados de cartão/IP já removidos no backend */
export interface OrderPayment {
  uid: string; code: string | null; status: string | null; charge_status: string | null;
  installments: number | null; installment_amount: Money; total: Money; auth_date: string | null;
  payment_method: { name: string | null; group: string | null } | null;
}

export interface EskolareOrder {
  eskolare_uid: string; order_number: string; order_group: string | null;
  external_id: string | null; type: string | null; legal_entity_type: string | null;
  status: string; cycle: number | null; site_slug: string; site_subdomain: string | null;
  seller: { display_name?: string; slug?: string } | null;
  customer_name: string | null; customer_cpf: string | null;
  customer_email: string | null; customer_phone: string | null;
  total: Money; subtotal_price: Money; discount_amount: Money; interest_amount: Money;
  tax_amount: Money; addition_amount: Money; invoiced_amount: Money;
  date_created: string | null; date_updated: string | null; date_authorized: string | null;
  date_invoiced: string | null; date_delivered: string | null;
  groups: OrderGroup[] | null; payments: OrderPayment[] | null; tags: string[] | null;
  is_reverted: boolean | null; status_envio: SyncStatus | null; sincronizado_em: string | null;
}

/** Resposta de GET /api/v1/eskolare/orders */
export interface OrdersPage {
  total: number;
  items: EskolareOrder[];
  resumo: { total: number; por_status: Record<string, number>; ultima_sync: string | null };
}

/** Linha de eskolare_payments. Dados de cartão (funding_instrument) e IP NÃO existem: descartados no sync (PCI). */
export interface EskolarePayment {
  eskolare_uid: string; order_uid: string | null; order_number: string | null;
  code: string | null; label: string | null; status: string; charge_status: string | null;
  amount: Money; subtotal: Money; addition_amount: Money; discount_amount: Money; interest_amount: Money;
  interest_rate: Money; monthly_interest_rate: Money; late_payment_fine: Money;
  installments: number | null; installment_amount: Money; captured_amount: Money; refunded_amount: Money;
  date_paid: string | null; due_date: string | null; late_payment_due_date: string | null;
  date_created: string | null; date_updated: string | null;
  payment_method: { code?: string; name?: string; group?: string; brand?: { name?: string } } | null;
  status_envio: SyncStatus | null; sincronizado_em: string | null;
}

/** Resposta de GET /api/v1/eskolare/payments */
export interface PaymentsPage {
  total: number;
  items: EskolarePayment[];
  resumo: { total: number; por_status: Record<string, number>; ultima_sync: string | null };
}

export interface EskolareLog {
  id: number; servico: string; entidade: string | null; entidade_uid: string | null;
  severidade: 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL';
  payload_enviado: any; resposta_erro: string | null; criado_em: string;
}

export interface SyncResult {
  status: string; orders_synced: number; payments_synced: number;
  errors: number; duration_ms: number;
}
export interface EskolareCustomer {
  eskolare_uid: string; full_name: string | null; email: string | null;
  tax_document: string | null; phone_number: string | null;
  status: string | null; is_active: boolean | null; sincronizado_em: string | null;
}

/** Resposta paginada de GET /api/v1/eskolare/customers */
export interface CustomersPage { total: number; items: EskolareCustomer[]; }

/** Progresso exibido na barra do SyncButton */
export interface SyncProgress { atual: number; total: number; }

/** Eventos SSE de POST /api/v1/eskolare/sync/customers/stream (ver SPEC_CUSTOMERS.md) */
export type SyncStreamEvent =
  | { status: 'starting' }
  | { status: 'started'; total_estimado: number }
  | { status: 'progress'; page: number; total_so_far: number; total_estimado: number; inseridos: number; erros: number }
  | { status: 'done'; total: number; inseridos: number; erros: number; duracao_s: number }
  | { status: 'error'; message: string };

export type SyncStreamDone = Extract<SyncStreamEvent, { status: 'done' }>;
