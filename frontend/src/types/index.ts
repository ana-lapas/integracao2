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
  /** RN-02/RN-14: baixas por parcela, quando a Eskolare saca. null = transações ainda não sincronizadas */
  baixas: { total: number; feitas: number; falhas: number } | null;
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
  contato_ca: { nome: string | null; vinculado: boolean } | null;   // null = identidade não confirmada
}

export type OrigemCliente = 'sophia_conta_azul' | 'sophia' | 'conta_azul' | 'eskolare';

/** Resposta paginada de GET /api/v1/eskolare/customers */
export interface CustomersPage {
  total: number;
  items: EskolareCustomer[];
  resumo: { total: number; por_origem: Partial<Record<OrigemCliente, number>>; confirmados: number };
}

/** Progresso exibido em <Progresso> */
export interface SyncProgress { atual: number; total: number; }

/** Eventos SSE de POST /api/v1/eskolare/sync/customers/stream (ver SPEC_CUSTOMERS.md) */
export type SyncStreamEvent =
  | { status: 'starting'; dry_run?: boolean }
  | { status: 'started'; total_estimado: number }
  | { status: 'progress'; page: number; total_so_far: number; total_estimado: number; inseridos: number; erros: number }
  | ({ status: 'done'; total: number; inseridos: number; erros: number; duracao_s: number } & Partial<ContaAzulSyncExtras>)
  | { status: 'error'; message: string };

export type SyncStreamDone = Extract<SyncStreamEvent, { status: 'done' }>;

/** Campos extras do `done` do sync Conta Azul (ver SPEC_CONTA_AZUL.md) */
export interface ContaAzulSyncExtras {
  receitas: number; parcelas: number; sem_mapeamento: number;   // entradas criadas em aberto (o sistema não dá baixa)
  verificar_manual: number; dry_run: boolean; aguardando_identidade: number; aguardando_escolha: number;
  pulados: { code: string; motivo: string }[];   // envio manual: escolhidos que não puderam ir
}

/** Contato do Conta Azul. `motivos`/`cpf_diferente` só nas sugestões de uma pessoa. */
export interface ContatoContaAzul {
  id: string; nome: string; cpf: string | null; emails: string[]; ativo: boolean;
  motivos?: MotivoSemelhanca[]; cpf_diferente?: boolean;
}

export type MotivoSemelhanca =
  'cpf_igual' | 'nome_igual' | 'nome_parecido' | 'email_igual' | 'email_parecido' | 'mesma_identidade';
export type SituacaoIdentidade = 'cpf_diferente' | 'analisar' | 'cpf_igual' | 'sem_semelhantes' | 'confirmada';
export type NomePadrao = 'sophia' | 'eskolare';

/** Um cadastro da Eskolare ou do Sophia. */
export interface RegistroPessoa {
  origem: NomePadrao; chave: string; nomes: string[]; cpfs: string[]; emails: string[]; alunos: string[]; tem_pedido: boolean;
  marcado: boolean; motivos: MotivoSemelhanca[]; cpf_diferente: boolean;
  identidade: { id: string; nome: string } | null;   // já pertence a outra identidade confirmada
}

export interface EscolhaContato { modo: 'auto' | 'usar' | 'criar'; id: string | null; nome: string | null; }

/** Pessoa com os registros marcados e as sugestões. Só vira identidade quando o usuário confirma. */
export interface Pessoa {
  base: string; situacao: SituacaoIdentidade; registros: RegistroPessoa[];
  nome: string | null; cpf: string | null; tem_pedido: boolean; contato: EscolhaContato;
  identidade: { id: string; confirmado_por: string | null; atualizado_em: string } | null;
}

/** GET /api/v1/identidades */
export interface IdentidadesPage {
  total: number; items: Pessoa[]; nome_padrao: NomePadrao;
  resumo: { total: number; por_situacao: Partial<Record<SituacaoIdentidade, number>> };
}

/** Item de POST /api/v1/identidades */
export interface IdentidadeIn {
  id: string | null; membros: { origem: NomePadrao; chave: string }[];
  nome: string; cpf: string | null; cpf_confirmado: boolean; contato: EscolhaContato;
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
  pendentes: number; enviados: number; erros: number;   // pedidos
  verificar_manual: number;
  aguardando_identidade: number;   // pedidos parados até confirmar a identidade do cliente
  aguardando_escolha: number;      // RN-13: pedidos com vários pagamentos, à espera da escolha
}

/** GET /api/v1/conta-azul/baixas */
export interface ResumoBaixas {
  aguardando_saque: number;    // parcela ainda não sacada pela Eskolare
  aguardando_entrada: number;  // sacada, mas a entrada ainda não foi enviada ao CA
  na_fila: number; feitas: number;
  falhas: number;              // falha definitiva: corrigir e "Tentar de novo"
  verificar: number;           // chargeback, estorno ou inconsistência (RN-15)
  ultimo_sync: string | null; fila_atrasada: number;
}

/** GET /api/v1/conta-azul/escolhas */
export interface EscolhaPagamentos {
  eskolare_uid: string; order_number: string; customer_name: string | null; total: Money;
  pagamentos: {
    uid: string; code: string; amount: Money; installments: number | null; installment_amount: Money;
    forma: string | null; date_paid: string | null; status_envio: SyncStatus; mensagem_erro: string | null;
  }[];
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

// --- Conciliação Eskolare (GET /api/v1/conciliacao-eskolare/...) -------------------------------
/** Status de conciliação (regras em backend/app/services/conciliacao_eskolare.py). */
export type ReconStatus =
  | 'OK' | 'REVERTIDO' | 'SEM_TX' | 'SEM_BATCHES' | 'CHARGEBACK' | 'TX_INCOMPLETAS'
  | 'DIVERGENTE_VALOR' | 'DIVERGENTE_TAXA' | 'NET_INCONSISTENTE' | 'DIVERGENTE_INSTALLMENTS' | 'COM_PENDENCIA';

/** Uma parcela = batch + installment (o batch da Eskolare é o pagamento inteiro). */
export interface ParcelaConciliacao {
  batch_uid: string; installment: number; batch_number: string | null;
  batch_status: string;                 // PENDING | AVAILABLE | WITHDRAWN | COMPLETED | REVERTED
  gross_amount: Money; commission_amount: Money; anticipation_amount: Money; net_amount: Money;
  conta_azul_baixa_id: string | null; data_saque: string | null;
  withdrawal_code: string | null; data_liquidacao: string | null;   // saque e liquidação, no nível do grupo
  recon_status: ReconStatus;
  ca_status: CaStatus; ca_motivo: string | null; ca_acao: AcaoCa | null; job_id: number | null;
  estado: EstadoConciliacao;            // coluna única "Situação / Próximo passo" (backend: estado_parcela)
}

/** Estado consolidado da parcela, na ordem de prioridade da tela (backend: ESTADOS). */
export type EstadoConciliacao =
  | 'VERIFICAR' | 'APAGADA' | 'ERRO_CA' | 'DIVERGENTE' | 'PRONTO_BAIXA' | 'PRONTO_ENVIO' | 'PROCESSANDO'
  | 'BLOQUEADO' | 'AGUARDANDO_SAQUE' | 'AGUARDANDO_LIBERACAO' | 'ESTORNADO' | 'CONCLUIDO';

/** Situação da parcela no Conta Azul (derivada no backend, services/conciliacao_eskolare.py). */
export type CaStatus = 'NAO_ENVIADO' | 'ENVIANDO' | 'EM_ABERTO' | 'BAIXADO' | 'ERRO' | 'VERIFICAR' | 'IGNORADO';
export type AcaoCa = 'enviar' | 'baixar' | 'reenviar';

/** Resposta de baixar/reenviar/recriar (services/conciliacao_acoes.py). */
export interface ResultadoAcaoCa {
  resultado: 'na_fila' | 'ja_feito' | 'enviar' | 'entrada_apagada' | 'pronto_para_enviar';
  job_id?: number; baixa_id?: string; payment_uid?: string; code?: string; parcelas?: number;
}

export interface JobBaixa {
  id: number; status: 'PENDING' | 'RUNNING' | 'DONE' | 'FAILED'; tentativas: number; ultimo_erro: string | null;
  status_envio: string | null; mensagem_erro: string | null; conta_azul_baixa_id: string | null; concluido: boolean;
}

export interface PagamentoConciliacao {
  payment_uid: string; code: string | null; order_number: string | null;
  amount: Money; installments: number | null; installment_amount: Money; date_paid: string | null;
  recon_status: ReconStatus; parcelas: ParcelaConciliacao[];
  progresso: Partial<Record<EstadoConciliacao, number>>;   // parcelas por estado (linha de progresso)
  prioridade: number;                                       // a pior parcela: define a ordem da lista
  pode_enviar: boolean;   // [Enviar pedido]: o envio é do pagamento inteiro (1 entrada com N parcelas)
  envio_bloqueado: string | null;   // por que o envio recusaria (mesma regra do envio); null = pode ir
  customer_name: string | null; order_date: string | null; itens: string[];   // do pedido, para reconhecer a linha
}

export interface ConciliacaoPage {
  results: PagamentoConciliacao[]; total: number;
  kpis: Partial<Record<ReconStatus, number>>; total_sem_filtro: number;
  kpis_estado: Partial<Record<EstadoConciliacao, number>>; total_parcelas: number;   // parcelas, antes do filtro ?estado=
  kpis_ca: Partial<Record<CaStatus, number>>;   // deep links ?ca= antigos
}

export interface ContextoPagamento {
  payment_uid: string; code: string; order_number: string | null; status: string;
  amount: Money; installments: number | null; date_paid: string | null; due_date: string | null;
  payment_method: { name?: string; group?: string } | null;
  customer_name: string | null; customer_cpf: string | null;
  soma_bruto: Money; soma_liquido: Money; n_parcelas: number; divergencia_valor: Money;
  customer_email: string | null; order_date: string | null; order_status: string | null; groups: OrderGroup[];
  status_envio: string | null; mensagem_erro: string | null; envio_bloqueado: string | null;
  entrada_ca: { evento_id: string | null; parcelas: number } | null;
}

export interface TransacaoEskolare {
  eskolare_uid: string; event: string; type: string | null; amount: Money; status: string;
  date: string | null; withdrawal_code: string | null; withdrawal_date: string | null;
}
