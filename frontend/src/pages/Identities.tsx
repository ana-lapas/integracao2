import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Fingerprint, ShieldCheck } from 'lucide-react';
import { api } from '../lib/api';
import { AcoesLinha } from '../components/AcoesLinha';
import { BarraFiltros, CampoBusca } from '../components/BarraFiltros';
import { IdentidadeModal } from '../components/IdentidadeModal';
import { Badge, Botao, Cabecalho, CardResumo, Chip, Paginacao } from '../components/ui';
import { IDENTIDADES_KEY, useConfirmarIdentidades, useNomePadrao } from '../hooks/useIdentidades';
import { mensagemErro } from '../lib/apiError';
import { plural } from '../lib/envioResultado';
import { ui } from '../lib/estilos';
import { ORIGEM_LABEL, SITUACOES, idRegistro, itemDoLote, podeIrNoLote, unicos } from '../lib/identidade';
import { fmtCPF } from '../lib/orderStatus';
import type { IdentidadesPage as IdentidadesResponse, NomePadrao, Pessoa, SituacaoIdentidade } from '../types';

const PAGE_SIZE = 50;
const MAX_LOTE = 300;
type Filtro = SituacaoIdentidade | 'pendente' | '';
const CHIPS: { valor: Filtro; label: string }[] = [
  { valor: 'pendente', label: 'Pendentes' },
  ...(Object.keys(SITUACOES) as SituacaoIdentidade[]).map(s => ({ valor: s, label: SITUACOES[s].label })),
];

/** "Selecionar todos" pega só os casos sem nada a analisar. Os demais, um a um. */
const semDuvida = (p: Pessoa) => podeIrNoLote(p) && p.situacao !== 'analisar';

/** RN-07, quem é quem: o sistema sugere, o usuário confirma. Sem confirmação, o pedido não é enviado. */
export function IdentitiesPage() {
  const [offset, setOffset] = useState(0);
  const [search, setSearch] = useState('');
  const [situacao, setSituacao] = useState<Filtro>('pendente');
  const [soComPedidos, setSoComPedidos] = useState(true);
  const [marcados, setMarcados] = useState<ReadonlyMap<string, Pessoa>>(new Map());
  const [aberto, setAberto] = useState<string | null>(null);
  const confirmar = useConfirmarIdentidades();
  const nomePadrao = useNomePadrao();

  const reiniciar = () => { setOffset(0); setMarcados(new Map()); };
  const lista = useQuery({
    queryKey: [IDENTIDADES_KEY, { offset, search, situacao, soComPedidos }],
    queryFn: async () => {
      const params = { limit: PAGE_SIZE, offset, so_com_pedidos: soComPedidos, ...(search.trim() && { search: search.trim() }), ...(situacao && { situacao }) };
      return (await api.get<IdentidadesResponse>('/api/v1/identidades', { params })).data;
    },
    placeholderData: keepPreviousData,
  });
  const total = lista.data?.total ?? 0;
  if (lista.data && !lista.isPlaceholderData && offset > 0 && offset >= total) setOffset(Math.max(0, Math.ceil(total / PAGE_SIZE) - 1) * PAGE_SIZE);
  const items = lista.data?.items ?? [];
  const por = lista.data?.resumo.por_situacao;
  const padrao = lista.data?.nome_padrao;
  const prontos = items.filter(semDuvida);

  const marcar = (ps: Pessoa[], ligar: boolean) => setMarcados(m => {
    const novo = new Map(m);
    ps.forEach(p => (ligar ? novo.set(p.base, p) : novo.delete(p.base)));
    return novo;
  });
  const confirmarLote = () => {
    const ps = [...marcados.values()].slice(0, MAX_LOTE);
    const unioes = ps.filter(p => p.registros.filter(r => r.marcado).length > 1).length;
    const ok = window.confirm(`Confirmar ${plural(ps.length, 'identidade', 'identidades')}?\n\nCom união de registros de CPF igual (coluna "Será unido com"): ${unioes}.\nCom um registro só: ${ps.length - unioes}.`);
    if (ok) confirmar.mutate(ps.map(itemDoLote), { onSuccess: () => marcar(ps, false) });
  };

  return (
    <div className={ui.pagina}>
      <Cabecalho icone={Fingerprint} titulo="Identidades"
        descricao="Confirme quais cadastros da Eskolare e do Sophia são a mesma pessoa, para ela virar um só contato no Conta Azul. Pedidos sem identidade confirmada não são enviados.">
        <div role="group" aria-label="Nome padrão" className="flex items-center gap-2 text-sm text-slate-500">
          Nome padrão:
          {(Object.keys(ORIGEM_LABEL) as NomePadrao[]).map(o => (
            <Chip key={o} ativo={padrao === o} onClick={() => { if (padrao !== o) { nomePadrao.mutate(o); setMarcados(new Map()); } }}>{ORIGEM_LABEL[o]}</Chip>
          ))}
        </div>
      </Cabecalho>

      <div className="mb-5 flex flex-wrap gap-3">
        <CardResumo titulo="Pessoas" valor={lista.data?.resumo.total ?? '—'} />
        <CardResumo titulo="Confirmadas" valor={por ? por.confirmada ?? 0 : '—'} cor="#059669" />
        <CardResumo titulo="CPF igual" valor={por ? por.cpf_igual ?? 0 : '—'} cor="#2563eb" />
        <CardResumo titulo="Sem semelhantes" valor={por ? por.sem_semelhantes ?? 0 : '—'} cor="#94a3b8" />
        <CardResumo titulo="Analisar" valor={por ? por.analisar ?? 0 : '—'} cor="#d97706" />
        <CardResumo titulo="CPF diferente" valor={por ? por.cpf_diferente ?? 0 : '—'} cor="#dc2626" />
      </div>

      <BarraFiltros total={total} ativo={!!search || situacao !== 'pendente' || !soComPedidos}
        onLimpar={() => { setSearch(''); setSituacao('pendente'); setSoComPedidos(true); reiniciar(); }}
        chips={<>
          {CHIPS.map(c => <Chip key={c.valor} ativo={situacao === c.valor} onClick={() => { setSituacao(situacao === c.valor ? '' : c.valor); reiniciar(); }}>{c.label}</Chip>)}
          <span className="mx-1 text-slate-300">|</span>
          <Chip ativo={soComPedidos} onClick={() => { setSoComPedidos(!soComPedidos); reiniciar(); }}>Só com pedidos a enviar</Chip>
        </>}>
        <CampoBusca valor={search} placeholder="Nome, e-mail, CPF ou aluno" onChange={v => { setSearch(v); reiniciar(); }} />
      </BarraFiltros>

      {lista.isLoading && <p>Carregando…</p>}
      {lista.isError && <p className={ui.erro}>{mensagemErro(lista.error)}</p>}

      {lista.data && (
        <>
          <div className={ui.tabelaBox}>
            <table className={ui.tabela}>
              <thead>
                <tr>
                  <th className={ui.th}>
                    <input type="checkbox" aria-label="Selecionar os casos sem dúvida desta página" title="Seleciona só CPF igual e Sem semelhantes"
                      disabled={!prontos.length || confirmar.isPending} checked={prontos.length > 0 && prontos.every(p => marcados.has(p.base))}
                      onChange={e => marcar(prontos, e.target.checked)} />
                  </th>
                  <th className={ui.th}>Nome do contato</th><th className={ui.th}>CPF</th><th className={ui.th}>E-mails</th>
                  <th className={ui.th}>Será unido com</th><th className={ui.th}>Situação</th><th className={`${ui.th} text-right!`}>Ações</th>
                </tr>
              </thead>
              <tbody>
                {items.map(p => {
                  const unidos = p.registros.filter(r => r.marcado);
                  const sugestoes = p.registros.length - unidos.length;
                  return (
                    <tr key={p.base} onClick={() => setAberto(p.base)} className={`${ui.linha} cursor-pointer ${marcados.has(p.base) ? 'bg-blue-50' : ''}`}>
                      <td className={ui.td} onClick={e => e.stopPropagation()}>
                        <input type="checkbox" aria-label={`Selecionar ${p.nome ?? p.base}`} checked={marcados.has(p.base)} disabled={!podeIrNoLote(p) || confirmar.isPending}
                          title={p.situacao === 'cpf_diferente' ? 'CPF diferente: revise individualmente' : undefined} onChange={e => marcar([p], e.target.checked)} />
                      </td>
                      <td className={ui.td}>{p.nome ?? '—'}</td>
                      <td className={`${ui.td} whitespace-nowrap`}>{p.cpf ? fmtCPF(p.cpf) : '—'}</td>
                      <td className={ui.td}>{unicos(unidos.flatMap(r => r.emails)).map(e => <div key={e}>{e}</div>)}</td>
                      <td className={ui.td}>
                        {unidos.filter(r => !(r.origem === 'eskolare' && r.chave === p.base)).map(r => (
                          <div key={idRegistro(r)} className="text-xs"><span className="text-slate-500">{ORIGEM_LABEL[r.origem]}:</span> {r.nomes.join(' / ') || '(sem nome)'}</div>
                        ))}
                        {sugestoes > 0 && <div className="text-xs font-medium text-amber-700">+ {plural(sugestoes, 'registro parecido', 'registros parecidos')} para analisar</div>}
                        {unidos.length === 1 && !sugestoes && <span className="text-slate-400">—</span>}
                      </td>
                      <td className={ui.td}><Badge classe={SITUACOES[p.situacao].classe} title={SITUACOES[p.situacao].dica}>{SITUACOES[p.situacao].label}</Badge></td>
                      <td className={ui.td}><AcoesLinha onEditar={() => setAberto(p.base)} /></td>
                    </tr>
                  );
                })}
                {items.length === 0 && <tr><td className={ui.td} colSpan={7}>Nenhuma pessoa com esses filtros.</td></tr>}
              </tbody>
            </table>
          </div>
          <Paginacao offset={offset} total={total} tamanho={PAGE_SIZE} onChange={setOffset} />
        </>
      )}

      {marcados.size > 0 && (
        <div className="fixed bottom-5 left-1/2 z-[800] flex -translate-x-1/2 items-center gap-3 rounded-xl border border-slate-200 bg-white px-5 py-3 shadow-xl">
          <Botao tom="azul" icone={ShieldCheck} disabled={confirmar.isPending} onClick={confirmarLote}>
            {confirmar.isPending ? 'Confirmando…' : `Confirmar ${plural(marcados.size, 'selecionada', 'selecionadas')}`}
          </Botao>
          <Botao tom="discreto" onClick={() => setMarcados(new Map())}>Limpar seleção</Botao>
        </div>
      )}
      {aberto && <IdentidadeModal alvo={{ origem: 'customers', uid: aberto }} onClose={() => setAberto(null)} />}
    </div>
  );
}
