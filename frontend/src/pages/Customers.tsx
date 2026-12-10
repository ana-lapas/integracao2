import { useState } from 'react';
import { Link } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Check, Users, X } from 'lucide-react';
import { api } from '../lib/api';
import { AcoesLinha } from '../components/AcoesLinha';
import { BarraFiltros, CampoBusca } from '../components/BarraFiltros';
import { SyncEskolare } from '../components/BotoesSync';
import { IdentidadeModal } from '../components/IdentidadeModal';
import { EsqueletoTabela } from '../components/Esqueleto';
import { FaixaKpis } from '../components/FaixaKpis';
import { Badge, Cabecalho, Paginacao, SeloSistema, Tabela } from '../components/ui';
import { useSyncClientes } from '../hooks/useSyncEskolare';
import { mensagemErro } from '../lib/apiError';
import { ui } from '../lib/estilos';
import { fmtCPF, fmtData, fmtDataCurta } from '../lib/orderStatus';
import { SISTEMAS, SISTEMAS_DA_ORIGEM } from '../lib/sistemas';
import type { Tom } from '../lib/tons';
import type { CustomersPage as CustomersResponse, EskolareCustomer, OrigemCliente } from '../types';

const PAGE_SIZE = 50;

/** Um card por origem: a API filtra uma de cada vez. */
const ORIGENS: { valor: OrigemCliente; label: string; tom: Tom; dica: string }[] = [
  { valor: 'sophia_conta_azul', label: 'Sophia + Conta Azul', tom: 'verde', dica: 'Já cadastrados nos dois sistemas' },
  { valor: 'sophia', label: 'Só Sophia', tom: SISTEMAS.sophia.tom, dica: 'No Sophia, mas não no Conta Azul' },
  { valor: 'conta_azul', label: 'Só Conta Azul', tom: SISTEMAS.conta_azul.tom, dica: 'No Conta Azul, mas não no Sophia' },
  { valor: 'eskolare', label: 'Só na Eskolare', tom: SISTEMAS.eskolare.tom, dica: 'Não encontrados no Sophia nem no Conta Azul' },
];

function Presenca({ ok, sistema, dica }: { ok: boolean; sistema: string; dica: string }) {
  return (
    <span title={dica} className={`inline-flex ${ok ? 'text-emerald-600' : 'text-slate-400'}`}>
      {ok ? <Check size={18} aria-hidden /> : <X size={18} aria-hidden />}
      <span className="sr-only">{ok ? `Presente no ${sistema}` : `Ausente no ${sistema}`}</span>
    </span>
  );
}

function Vinculo({ c }: { c: EskolareCustomer['contato_ca'] }) {
  if (!c) return <Badge tom="cinza" title="Confirme a identidade para liberar o envio">Pendente</Badge>;
  return (
    <>
      {c.vinculado
        ? <Badge tom="verde" title="Contato do Conta Azul definido">Vinculado</Badge>
        : <Badge tom="azul" title="Identidade confirmada. O contato será achado ou criado no primeiro envio">Confirmado</Badge>}
      {c.nome && <div className="mt-1 text-xs text-slate-500">{c.nome}</div>}
    </>
  );
}

const dicaSophia = (s: EskolareCustomer['sophia']) =>
  s ? `${s.nome ?? 'Sem nome no Sophia'} (encontrado pelo ${s.por === 'nome' ? 'nome' : 'e-mail'})` : 'Não encontrado por nome nem e-mail';

/** Aba de clientes: conferência com Sophia e Conta Azul + vínculo de contato. */
export function CustomersPage() {
  const [offset, setOffset] = useState(0);
  const [search, setSearch] = useState('');
  const [origem, setOrigem] = useState<OrigemCliente | ''>('');
  const [editando, setEditando] = useState<string | null>(null);
  const sync = useSyncClientes();

  const customers = useQuery({
    queryKey: ['customers', { offset, search, origem }],
    queryFn: async () => {
      const params = { limit: PAGE_SIZE, offset, ...(search.trim() && { search: search.trim() }), ...(origem && { origem }) };
      return (await api.get<CustomersResponse>('/api/v1/eskolare/customers', { params })).data;
    },
    placeholderData: keepPreviousData,
  });

  const total = customers.data?.total ?? 0;
  const resumo = customers.data?.resumo;
  const filtrar = (o: OrigemCliente | '') => { setOrigem(o); setOffset(0); };

  return (
    <div className={ui.pagina}>
      <Cabecalho icone={Users} titulo="Clientes"
        descricao="Responsáveis vindos da Eskolare. Confira se já existem no Sophia e no Conta Azul e confirme a identidade de cada um.">
        <SyncEskolare oQue="clientes" mutation={sync.mutation} progress={sync.progress}
          resumo={d => `${d.total} clientes processados, ${d.inseridos} gravados, ${d.erros} erros.`} />
      </Cabecalho>

      <BarraFiltros total={customers.data?.total} ativo={!!search || !!origem} onLimpar={() => { setSearch(''); setOrigem(''); setOffset(0); }}
        kpis={(
          <FaixaKpis total={resumo?.total} ativos={origem ? [origem] : []} onTotal={() => filtrar('')} onAlternar={o => filtrar(origem === o ? '' : o)}
            itens={resumo ? ORIGENS.map(o => ({ ...o, n: resumo.por_origem[o.valor] ?? 0 })).filter(o => o.n || origem === o.valor) : []}>
            {resumo && (
              <Link to="/identities" className={`${ui.link} px-3 text-[13px] tabular-nums`}>
                {resumo.confirmados} de {resumo.total} identidades confirmadas →
              </Link>
            )}
          </FaixaKpis>
        )}>
        <CampoBusca valor={search} placeholder="nome ou e-mail" onChange={v => { setSearch(v); setOffset(0); }} />
      </BarraFiltros>

      {customers.isLoading && <EsqueletoTabela colunas={7} rotulo="Conferindo clientes no Sophia e no Conta Azul…" />}
      {customers.isError && <p className={ui.erro}>{mensagemErro(customers.error)}</p>}

      {customers.data && (
        <>
          <Tabela atualizando={customers.isPlaceholderData}>
              <thead>
                <tr>
                  <th className={ui.th}>Nome</th><th className={ui.th}>E-mail</th><th className={ui.th}>CPF</th>
                  <th className={ui.th}>Sophia</th><th className={ui.th}>Conta Azul</th><th className={ui.th}>Origem</th>
                  <th className={ui.th}>Status de Vínculo no CA</th><th className={ui.th}>Sincronizado em</th><th className={`${ui.th} text-right!`}>Ações</th>
                </tr>
              </thead>
              <tbody>
                {customers.data.items.map(c => (
                  <tr key={c.eskolare_uid} className={ui.linha}>
                    <td className={`${ui.td} min-w-28`}>
                      {c.full_name || (c.nome_pedido
                        ? <span title="Sem nome no cadastro: este é o nome usado nos pedidos">{c.nome_pedido} <span className="text-xs text-slate-400">(do pedido)</span></span>
                        : '—')}
                    </td>
                    <td className={ui.td}>{c.email ?? '—'}</td>
                    <td className={`${ui.td} ${ui.num}`}>{fmtCPF(c.tax_document)}</td>
                    <td className={ui.td}><Presenca ok={!!c.sophia} sistema="Sophia" dica={dicaSophia(c.sophia)} /></td>
                    <td className={ui.td}><Presenca ok={!!c.conta_azul} sistema="Conta Azul" dica={c.conta_azul?.nome ?? 'Não encontrado pelo nome'} /></td>
                    <td className={ui.td}><span className="inline-flex flex-wrap gap-1">{SISTEMAS_DA_ORIGEM[c.origem].map(x => <SeloSistema key={x} sistema={x} />)}</span></td>
                    <td className={ui.td}><Vinculo c={c.contato_ca} /></td>
                    <td className={`${ui.td} ${ui.num}`} title={fmtData(c.sincronizado_em)}>{fmtDataCurta(c.sincronizado_em)}</td>
                    <td className={ui.td}><AcoesLinha onEditar={() => setEditando(c.eskolare_uid)} /></td>
                  </tr>
                ))}
                {customers.data.items.length === 0 && (
                  <tr><td className={ui.td} colSpan={9}>
                    {resumo?.total ? 'Nenhum cliente com esses filtros. Use “Limpar filtros” para ver todos.' : 'Ainda não há clientes. Clique em “Sincronizar Eskolare” para trazê-los.'}
                  </td></tr>
                )}
              </tbody>
          </Tabela>
          <p className="mt-3 mb-0 text-xs text-slate-500">
            <strong>Sophia</strong> e <strong>Conta Azul</strong> mostram onde o responsável já está cadastrado (no Conta Azul, pela conta de produção).{' '}
            <strong>Status de Vínculo</strong> mostra o contato que o envio vai usar na conta conectada agora.
          </p>
          <Paginacao offset={offset} total={total} tamanho={PAGE_SIZE} onChange={setOffset} />
        </>
      )}
      {editando && <IdentidadeModal alvo={{ origem: 'customers', uid: editando }} onClose={() => setEditando(null)} />}
    </div>
  );
}
