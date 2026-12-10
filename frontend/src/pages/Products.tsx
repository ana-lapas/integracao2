import { useState } from 'react';
import { Link } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Tags } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '../lib/api';
import { mensagemErro } from '../lib/apiError';
import { BarraFiltros, CampoBusca } from '../components/BarraFiltros';
import { SyncEskolare } from '../components/BotoesSync';
import { EsqueletoTabela } from '../components/Esqueleto';
import { FaixaKpis } from '../components/FaixaKpis';
import { Badge, Cabecalho, Paginacao, Tabela } from '../components/ui';
import { useSyncProdutos } from '../hooks/useSyncEskolare';
import { ui } from '../lib/estilos';
import type { EskolareProduct, OpcaoContaAzul, ProductsPage as ProductsResponse } from '../types';

const PAGE_SIZE = 50;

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
        {atual ? <Badge tom="verde">Mapeado</Badge> : <Badge tom="cinza">Pendente</Badge>}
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

  const filtrar = (v: string) => { setStatus(v); setOffset(0); };
  const total = products.data?.total ?? 0;
  const resumo = products.data?.resumo;
  const paginas = Math.max(1, Math.ceil(total / PAGE_SIZE));
  // No filtro "Pendentes", mapear os últimos itens pode esvaziar a página atual
  if (products.data && !products.isPlaceholderData && offset > 0 && offset >= total) setOffset((paginas - 1) * PAGE_SIZE);

  return (
    <div className={ui.pagina}>
      <Cabecalho icone={Tags} titulo="Produtos"
        descricao={<>
          <strong>Rateio:</strong> o valor inteiro da receita vai para a categoria do <strong>item mais caro</strong> do pedido. Se ele estiver pendente, vale a
          categoria padrão das <Link to="/settings" className={ui.link}>Configurações</Link>.
        </>}>
        <SyncEskolare oQue="produtos" mutation={sync} resumo={d => `${d.catalogo} produtos do catálogo, ${d.pedidos} de pedidos, ${d.erros} erros.`} />
      </Cabecalho>

      {categorias.isError && <p className={ui.erro}>Categorias: {mensagemErro(categorias.error)}</p>}
      {categorias.data?.length === 0 && (
        <p className={ui.aviso}>
          Nenhuma categoria carregada. Vá em <Link to="/settings" className={ui.link}>Configurações</Link> e clique em “Sincronizar Categorias do CA”.
        </p>
      )}

      <BarraFiltros total={products.data?.total} ativo={!!search || !!status} onLimpar={() => { setSearch(''); setStatus(''); setOffset(0); }}
        kpis={<FaixaKpis total={resumo?.total} ativos={status ? [status] : []} onTotal={() => filtrar('')} onAlternar={v => filtrar(status === v ? '' : v)}
          itens={resumo ? [
            { valor: 'pendente', label: 'Pendentes', n: resumo.pendentes, tom: 'cinza', dica: 'Usam a categoria padrão' },
            { valor: 'mapeado', label: 'Mapeados', n: resumo.mapeados, tom: 'verde', dica: 'Têm categoria do Conta Azul' },
          ] : []} />}>
        <CampoBusca valor={search} placeholder="título do produto" onChange={v => { setSearch(v); setOffset(0); }} />
      </BarraFiltros>

      {products.isLoading && <EsqueletoTabela colunas={3} rotulo="Carregando produtos…" />}
      {products.isError && <p className={ui.erro}>{mensagemErro(products.error)}</p>}

      {products.data && (
        <>
          <Tabela atualizando={products.isPlaceholderData}>
              <thead><tr><th className={ui.th}>Título</th><th className={ui.th}>Status</th><th className={ui.th}>Categoria no Conta Azul</th></tr></thead>
              <tbody>
                {products.data.items.map(p => <ProductRow key={p.eskolare_uid} produto={p} categorias={categorias.data ?? []} />)}
                {products.data.items.length === 0 && (
                  <tr><td className={ui.td} colSpan={3}>
                    {resumo?.total ? 'Nenhum produto com esses filtros. Use “Limpar filtros” para ver todos.' : 'Ainda não há produtos. Clique em “Sincronizar Eskolare” para trazê-los.'}
                  </td></tr>
                )}
              </tbody>
          </Tabela>
          <Paginacao offset={offset} total={total} tamanho={PAGE_SIZE} onChange={setOffset} />
        </>
      )}
    </div>
  );
}
