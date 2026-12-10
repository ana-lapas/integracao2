import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Check, Users, X } from 'lucide-react';
import { api } from '../lib/api';
import { AcoesLinha } from '../components/AcoesLinha';
import { BarraFiltros, CampoBusca } from '../components/BarraFiltros';
import { SyncEskolare } from '../components/BotoesSync';
import { IdentidadeModal } from '../components/IdentidadeModal';
import { Badge, Cabecalho, CardResumo, Chip, Paginacao } from '../components/ui';
import { useSyncClientes } from '../hooks/useSyncEskolare';
import { mensagemErro } from '../lib/apiError';
import { ui } from '../lib/estilos';
import { fmtCPF, fmtData } from '../lib/orderStatus';
import type { CustomersPage as CustomersResponse, EskolareCustomer, OrigemCliente } from '../types';

const PAGE_SIZE = 50;

/** Onde o responsável já está cadastrado (além da Eskolare, de onde todos vêm). */
const ORIGENS: Record<OrigemCliente, { label: string; classe: string }> = {
  sophia_conta_azul: { label: 'Sophia + Conta Azul', classe: 'bg-emerald-100 text-emerald-700' },
  sophia:            { label: 'Sophia',              classe: 'bg-blue-100 text-blue-700' },
  conta_azul:        { label: 'Conta Azul',          classe: 'bg-violet-100 text-violet-700' },
  eskolare:          { label: 'Só Eskolare',         classe: 'bg-slate-100 text-slate-600' },
};

function Presenca({ ok, sistema, dica }: { ok: boolean; sistema: string; dica: string }) {
  return (
    <span title={dica} className={`inline-flex ${ok ? 'text-emerald-600' : 'text-slate-400'}`}>
      {ok ? <Check size={18} aria-hidden /> : <X size={18} aria-hidden />}
      <span className="sr-only">{ok ? `Presente no ${sistema}` : `Ausente no ${sistema}`}</span>
    </span>
  );
}

function Vinculo({ c }: { c: EskolareCustomer['contato_ca'] }) {
  if (!c) return <Badge classe="bg-slate-100 text-slate-600" title="Confirme a identidade para liberar o envio">Pendente</Badge>;
  return (
    <>
      {c.vinculado
        ? <Badge classe="bg-emerald-100 text-emerald-700" title="Contato do Conta Azul definido">Vinculado</Badge>
        : <Badge classe="bg-blue-100 text-blue-700" title="Identidade confirmada. O contato será achado ou criado no primeiro envio">Confirmado</Badge>}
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
  const contar = (...os: OrigemCliente[]) => (resumo ? os.reduce((n, o) => n + (resumo.por_origem[o] ?? 0), 0) : '—');

  return (
    <div className={ui.pagina}>
      <Cabecalho icone={Users} titulo="Clientes"
        descricao="Responsáveis vindos da Eskolare. Confira se já existem no Sophia e no Conta Azul e confirme a identidade de cada um.">
        <SyncEskolare mutation={sync.mutation} progress={sync.progress}
          resumo={d => `${d.total} clientes processados, ${d.inseridos} gravados, ${d.erros} erros.`} />
      </Cabecalho>

      <div className="mb-5 flex flex-wrap gap-3">
        <CardResumo titulo="Total" valor={resumo?.total ?? '—'} />
        <CardResumo titulo="No Sophia" valor={contar('sophia', 'sophia_conta_azul')} cor="#2563eb" />
        <CardResumo titulo="No Conta Azul" valor={contar('conta_azul', 'sophia_conta_azul')} cor="#059669" />
        <CardResumo titulo="Só na Eskolare" valor={contar('eskolare')} cor="#94a3b8" />
        <CardResumo titulo="Identidades confirmadas" valor={resumo?.confirmados ?? '—'} cor="#059669" />
      </div>

      <BarraFiltros total={total} ativo={!!search || !!origem} onLimpar={() => { setSearch(''); setOrigem(''); setOffset(0); }}
        chips={(Object.keys(ORIGENS) as OrigemCliente[]).map(o => (
          <Chip key={o} ativo={origem === o} onClick={() => { setOrigem(origem === o ? '' : o); setOffset(0); }}>{ORIGENS[o].label}</Chip>
        ))}>
        <CampoBusca valor={search} placeholder="Nome ou e-mail" onChange={v => { setSearch(v); setOffset(0); }} />
      </BarraFiltros>

      {customers.isLoading && <p>Carregando…</p>}
      {customers.isError && <p className={ui.erro}>{mensagemErro(customers.error)}</p>}

      {customers.data && (
        <>
          <div className={ui.tabelaBox}>
            <table className={ui.tabela}>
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
                    <td className={ui.td}>
                      {c.full_name || (c.nome_pedido
                        ? <span title="Sem nome no cadastro: este é o nome usado nos pedidos">{c.nome_pedido} <span className="text-xs text-slate-400">(do pedido)</span></span>
                        : '—')}
                    </td>
                    <td className={ui.td}>{c.email ?? '—'}</td>
                    <td className={`${ui.td} whitespace-nowrap`}>{fmtCPF(c.tax_document)}</td>
                    <td className={ui.td}><Presenca ok={!!c.sophia} sistema="Sophia" dica={dicaSophia(c.sophia)} /></td>
                    <td className={ui.td}><Presenca ok={!!c.conta_azul} sistema="Conta Azul" dica={c.conta_azul?.nome ?? 'Não encontrado pelo nome'} /></td>
                    <td className={ui.td}><Badge classe={ORIGENS[c.origem].classe}>{ORIGENS[c.origem].label}</Badge></td>
                    <td className={ui.td}><Vinculo c={c.contato_ca} /></td>
                    <td className={`${ui.td} whitespace-nowrap`}>{fmtData(c.sincronizado_em)}</td>
                    <td className={ui.td}><AcoesLinha onEditar={() => setEditando(c.eskolare_uid)} /></td>
                  </tr>
                ))}
                {customers.data.items.length === 0 && (
                  <tr><td className={ui.td} colSpan={9}>
                    {resumo?.total ? 'Nenhum cliente com esses filtros.' : 'Nenhum cliente. Clique em “Sincronizar Eskolare”.'}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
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
