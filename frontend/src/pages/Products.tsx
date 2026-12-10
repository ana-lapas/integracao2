import { useState } from 'react';
import { Link } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Info, Tags } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '../lib/api';
import { mensagemErro } from '../lib/apiError';
import { BarraFiltros, CampoBusca } from '../components/BarraFiltros';
import { SyncEskolare } from '../components/BotoesSync';
import { Badge, Cabecalho, CardResumo, Chip, Paginacao } from '../components/ui';
import { useSyncProdutos } from '../hooks/useSyncEskolare';
import { ui } from '../lib/estilos';
import type { EskolareProduct, OpcaoContaAzul, ProductsPage as ProductsResponse } from '../types';

const PAGE_SIZE = 50;
const FILTROS = [
  { valor: '', label: 'Todos' },
  { valor: 'pendente', label: 'Pendentes' },
  { valor: 'mapeado', label: 'Mapeados' },
];

/** Linha com mutation própria: salvando/erro aparecem só no produto alterado. */
function ProductRow({ produto, categorias }: { produto: EskolareProduct; categorias: OpcaoContaAzul[] }) {
  const qc = useQueryClient();
  const salvar = useMutation<unknown, Error, string>({
    mutationFn: (id) => api.patch(`/api/v1/eskolare/products/${produto.eskolare_uid}`, {
      conta_azul_uuid: id || null,
      categoria_conta_azul: categorias.find(c => c.id === id)?.nome ?? null,
    }),
    onSuccess: (_, id) => {
      toast.success(`${produto.title}: ${categorias.find(c => c.id === id)?.nome ?? 'categoria padrão'}.`);
      return qc.invalidateQueries({ queryKey: ['products'] });   // o select só destrava depois de recarregar
    },
    onError: (e) => toast.error(`Não foi possível salvar a categoria: ${mensagemErro(e)}`),
  });
  const atual = produto.conta_azul_uuid ?? '';
  const foraDaLista = atual !== '' && !categorias.some(c => c.id === atual);

  return (
    <tr className={ui.linha}>
      <td className={ui.td}>{produto.title}</td>
      <td className={ui.td}>
        {atual ? <Badge classe="bg-emerald-100 text-emerald-700">Mapeado</Badge> : <Badge classe="bg-slate-100 text-slate-600">Pendente</Badge>}
      </td>
      <td className={ui.td}>
        <select
          aria-label={`Categoria no Conta Azul de ${produto.title}`}
          value={salvar.isPending ? salvar.variables : atual}
          disabled={salvar.isPending || categorias.length === 0}
          onChange={(e) => salvar.mutate(e.target.value)}
          className={`${ui.input} w-full max-w-96 cursor-pointer`}
        >
          <option value="">— Usar categoria padrão —</option>
          {foraDaLista && <option value={atual}>{produto.categoria_conta_azul ?? atual}</option>}
          {categorias.map(c => <option key={c.id} value={c.id}>{c.nome}</option>)}
        </select>
        {salvar.isPending && <span className="ml-2 text-slate-500">Salvando…</span>}
      </td>
    </tr>
  );
}

/** Mapeamento produto da Eskolare → categoria do Conta Azul. Cada escolha é salva na hora. */
export function ProductsPage() {
  const [offset, setOffset] = useState(0);
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const sync = useSyncProdutos();

  const products = useQuery({
    queryKey: ['products', { offset, search, status }],
    queryFn: async () => {
      const params = { limit: PAGE_SIZE, offset, ...(search.trim() && { search: search.trim() }), ...(status && { status }) };
      return (await api.get<ProductsResponse>('/api/v1/eskolare/products', { params })).data;
    },
    placeholderData: keepPreviousData,
  });
  const categorias = useQuery({
    queryKey: ['conta-azul-categorias'],
    queryFn: async () => (await api.get<OpcaoContaAzul[]>('/api/v1/conta-azul/categorias')).data,
  });

  const total = products.data?.total ?? 0;
  const resumo = products.data?.resumo;
  const paginas = Math.max(1, Math.ceil(total / PAGE_SIZE));
  // No filtro "Pendentes", mapear os últimos itens pode esvaziar a página atual
  if (products.data && !products.isPlaceholderData && offset > 0 && offset >= total) setOffset((paginas - 1) * PAGE_SIZE);

  return (
    <div className={ui.pagina}>
      <Cabecalho icone={Tags} titulo="Produtos"
        descricao="Escolha a categoria do Conta Azul de cada produto. Ela define o rateio da receita no momento do envio.">
        <SyncEskolare mutation={sync} resumo={d => `${d.catalogo} produtos do catálogo, ${d.pedidos} de pedidos, ${d.erros} erros.`} />
      </Cabecalho>

      <div className="mb-5 flex gap-3 rounded-xl bg-blue-50 p-4 text-sm text-blue-900">
        <Info size={18} className="shrink-0" aria-hidden />
        <div>
          <strong>Como o rateio é calculado:</strong> o valor inteiro da receita vai para a categoria do <strong>item mais caro</strong> do pedido.
          Se esse item estiver pendente, vale a categoria padrão das <Link to="/settings" className={ui.link}>Configurações</Link>.
        </div>
      </div>

      {categorias.isError && <p className={ui.erro}>Categorias: {mensagemErro(categorias.error)}</p>}
      {categorias.data?.length === 0 && (
        <p className={ui.aviso}>
          Nenhuma categoria carregada. Vá em <Link to="/settings" className={ui.link}>Configurações</Link> e clique em “Sincronizar Categorias do CA”.
        </p>
      )}

      <div className="mb-5 flex flex-wrap gap-3">
        <CardResumo titulo="Total" valor={resumo?.total ?? '—'} />
        <CardResumo titulo="Mapeados" valor={resumo?.mapeados ?? '—'} cor="#059669" />
        <CardResumo titulo="Pendentes" valor={resumo?.pendentes ?? '—'} cor="#94a3b8" />
      </div>

      <BarraFiltros total={total} ativo={!!search || !!status} onLimpar={() => { setSearch(''); setStatus(''); setOffset(0); }}
        chips={FILTROS.map(f => (
          <Chip key={f.valor} ativo={status === f.valor} onClick={() => { setStatus(f.valor); setOffset(0); }}>{f.label}</Chip>
        ))}>
        <CampoBusca valor={search} placeholder="Título do produto" onChange={v => { setSearch(v); setOffset(0); }} />
      </BarraFiltros>

      {products.isLoading && <p>Carregando…</p>}
      {products.isError && <p className={ui.erro}>{mensagemErro(products.error)}</p>}

      {products.data && (
        <>
          <div className={ui.tabelaBox}>
            <table className={ui.tabela}>
              <thead><tr><th className={ui.th}>Título</th><th className={ui.th}>Status</th><th className={ui.th}>Categoria no Conta Azul</th></tr></thead>
              <tbody>
                {products.data.items.map(p => <ProductRow key={p.eskolare_uid} produto={p} categorias={categorias.data ?? []} />)}
                {products.data.items.length === 0 && (
                  <tr><td className={ui.td} colSpan={3}>
                    {resumo?.total ? 'Nenhum produto com esses filtros.' : 'Nenhum produto. Clique em “Sincronizar Eskolare”.'}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
          <Paginacao offset={offset} total={total} tamanho={PAGE_SIZE} onChange={setOffset} />
        </>
      )}
    </div>
  );
}
