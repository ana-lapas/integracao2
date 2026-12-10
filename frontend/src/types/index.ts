export type SyncStatus = 'PENDENTE_ENVIO' | 'ENVIANDO' | 'ENVIADO' | 'ERRO' | 'VERIFICAR_MANUAL' | 'IGNORADO';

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
  /** Pagamentos autorizados (de eskolare_payments, não do snapshot `payments`) */
  pagamentos_envio: { uid: string; status_envio: SyncStatus | null }[];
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
  customer_name: string | null;   // do pedido
  status_envio: SyncStatus | null; mensagem_erro: string | null; sincronizado_em: string | null;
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
  nome_pedido: string | null;                                   // nome usado nos pedidos do mesmo e-mail
  sophia: { nome: string | null; por: 'nome' | 'email' } | null;   // existe em student_responsible
  conta_azul: { nome: string } | null;                          // existe em conta_azul_contato
  origem: OrigemCliente;
  contato_ca: { nome: string | null; origem: 'manual' | 'automatico' } | null;   // o que o envio vai usar
}

export type OrigemCliente = 'sophia_conta_azul' | 'sophia' | 'conta_azul' | 'eskolare';

/** Resposta paginada de GET /api/v1/eskolare/customers */
export interface CustomersPage {
  total: number;
  items: EskolareCustomer[];
  resumo: { total: number; por_origem: Partial<Record<OrigemCliente, number>>; vinculados: number };
}

/** Progresso exibido em <Progresso> */
export interface SyncProgress { atual: number; total: number; }

/** Eventos SSE de POST /api/v1/eskolare/sync/customers/stream (ver SPEC_CUSTOMERS.md) */
export type SyncStreamEvent =
  | { status: 'starting'; dry_run?: boolean }
  | { status: 'started'; total_estimado: number; fase?: string }
  | { status: 'progress'; page: number; total_so_far: number; total_estimado: number; inseridos: number; erros: number; fase?: string }
  | ({ status: 'done'; total: number; inseridos: number; erros: number; duracao_s: number } & Partial<ContaAzulSyncExtras>)
  | { status: 'error'; message: string };

export type SyncStreamDone = Extract<SyncStreamEvent, { status: 'done' }>;

/** Campos extras do `done` do sync Conta Azul (ver SPEC_CONTA_AZUL.md) */
export interface ContaAzulSyncExtras {
  receitas: number; baixas: number; aguardando: number; sem_mapeamento: number;
  verificar_manual: number; dry_run: boolean;
  pulados: { code: string; motivo: string }[];   // envio manual: escolhidos que não puderam ir
}

/** GET /api/v1/conta-azul/contatos (documento já mascarado) */
export interface ContatoContaAzul { id: string; nome: string; documento: string | null; email: string | null; }

/** GET/PUT/DELETE /api/v1/conta-azul/{payments|orders|customers}/{uid}/contato */
export interface ContatoVinculado {
  customer_name: string | null; customer_email: string | null;
  vinculo: { id: string; nome: string | null } | null;
}

/** GET /api/v1/conta-azul/status */
export interface ContaAzulStatus {
  conectado: boolean;
  expira_em: string | null;
  atualizado_em: string | null;
  ambiente: 'production' | 'development';
  dry_run: boolean;
  data_corte: string;
  config_ok: boolean;
  pendentes: { receitas: number; baixas: number };
  enviados: { receitas: number; baixas: number };
  erros: { receitas: number; baixas: number };
  verificar_manual: number;
}

/** Opção de select vinda do Conta Azul (categoria ou conta financeira) */
export interface OpcaoContaAzul { id: string; nome: string; }

/** GET/POST /api/v1/conta-azul/configuracoes */
export interface ContaAzulConfig { id: number; conta_financeira: string; categoria: string; }
export interface ContaAzulConfiguracoes {
  config: ContaAzulConfig | null;
  contas: OpcaoContaAzul[];
  categorias: OpcaoContaAzul[];
  aviso: string | null;   // preenchido quando não deu para ler as contas do CA
}

/** Produto da Eskolare + categoria do Conta Azul (null = pendente) */
export interface EskolareProduct {
  eskolare_uid: string; title: string; product_class: string | null; origem: 'catalogo' | 'pedido';
  conta_azul_uuid: string | null; categoria_conta_azul: string | null; sincronizado_em: string;
}

/** Resposta de GET /api/v1/eskolare/products */
export interface ProductsPage {
  total: number;
  items: EskolareProduct[];
  resumo: { total: number; mapeados: number; pendentes: number };
}

/** Resposta de POST /api/v1/eskolare/sync/products */
export interface SyncProductsResult { total: number; catalogo: number; pedidos: number; erros: number; duracao_s: number; }
