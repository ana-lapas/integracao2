import { useState } from 'react';
import { Link } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { mensagemErro } from '../lib/apiError';
import { SyncButton } from '../components/SyncButton';
import { useEskolareSync } from '../hooks/useEskolareSync';
import type { EskolareProduct, OpcaoContaAzul, ProductsPage as ProductsResponse, SyncProductsResult } from '../types';

const PAGE_SIZE = 50;
const INVALIDATE = ['products'];
const FILTROS = [
  { valor: '', label: 'Todos' },
  { valor: 'pendente', label: 'Pendentes' },
  { valor: 'mapeado', label: 'Mapeados' },
];

const th: React.CSSProperties = { textAlign: 'left', padding: '8px 10px', borderBottom: '2px solid #ccc' };
const td: React.CSSProperties = { padding: '6px 10px', borderBottom: '1px solid #eee' };

/** Linha com mutation própria: salvando/erro aparecem só no produto alterado. */
function ProductRow({ produto, categorias }: { produto: EskolareProduct; categorias: OpcaoContaAzul[] }) {
  const qc = useQueryClient();
  const salvar = useMutation<unknown, Error, string>({
    mutationFn: (id) => api.patch(`/api/v1/eskolare/products/${produto.eskolare_uid}`, {
      conta_azul_uuid: id || null,
      categoria_conta_azul: categorias.find(c => c.id === id)?.nome ?? null,
    }),
    // devolve a Promise: o select só destrava depois que a lista recarregar
    onSuccess: () => qc.invalidateQueries({ queryKey: INVALIDATE }),
  });
  const atual = produto.conta_azul_uuid ?? '';
  const foraDaLista = atual !== '' && !categorias.some(c => c.id === atual);

  return (
    <tr>
      <td style={td}>{produto.title}</td>
      <td style={{ ...td, whiteSpace: 'nowrap' }}>{atual ? '✅ Mapeado' : '⏳ Pendente'}</td>
      <td style={td}>
        <select
          aria-label={`Categoria no Conta Azul de ${produto.title}`}
          value={salvar.isPending ? salvar.variables : atual}
          disabled={salvar.isPending || categorias.length === 0}
          onChange={(e) => salvar.mutate(e.target.value)}
          style={{ padding: 4, width: '100%', maxWidth: 360 }}
        >
          <option value="">— Usar categoria padrão —</option>
          {foraDaLista && <option value={atual}>{produto.categoria_conta_azul ?? atual}</option>}
          {categorias.map(c => <option key={c.id} value={c.id}>{c.nome}</option>)}
        </select>
        {salvar.isPending && <span style={{ marginLeft: 8, color: '#666' }}>Salvando…</span>}
        {salvar.isError && <div style={{ color: '#dc3545', fontSize: 13 }}>❌ {mensagemErro(salvar.error)}</div>}
      </td>
    </tr>
  );
}

/** Mapeamento produto da Eskolare → categoria do Conta Azul. Cada escolha é salva na hora. */
export function ProductsPage() {
  const [offset, setOffset] = useState(0);
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const sync = useEskolareSync<SyncProductsResult>('/api/v1/eskolare/sync/products', INVALIDATE);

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
  const pagina = Math.floor(offset / PAGE_SIZE) + 1;

  return (
    <div style={{ padding: 24, fontFamily: 'system-ui' }}>
      <h1>🏷️ Produtos</h1>
      <p style={{ color: '#666' }}>
        Escolha a categoria do Conta Azul de cada produto. Os pendentes usam a categoria padrão das <Link to="/settings">Configurações</Link>.
      </p>

      <div style={{ marginBottom: 16 }}>
        <SyncButton
          mutation={sync}
          label="🔄 Sincronizar Produtos"
          successLabel={(d) => `${d.catalogo} do catálogo, ${d.pedidos} de pedidos, ${d.erros} erros (${d.duracao_s}s)`}
        />
      </div>

      {categorias.isError && <p style={{ color: '#dc3545' }}>❌ Categorias: {mensagemErro(categorias.error)}</p>}
      {categorias.data?.length === 0 && (
        <p style={{ background: '#fff3cd', padding: 10, borderRadius: 4 }}>
          ⚠️ Nenhuma categoria carregada. Vá em <Link to="/settings">Configurações</Link> e clique em “Sincronizar Categorias do CA”.
        </p>
      )}

      <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', marginBottom: 12 }}>
        <label>Busca:{' '}
          <input value={search} maxLength={100} placeholder="título do produto" style={{ padding: 4, width: 240 }}
            onChange={(e) => { setSearch(e.target.value); setOffset(0); }} />
        </label>
        <label>Mostrar:{' '}
          <select value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }} style={{ padding: 4 }}>
            {FILTROS.map(f => <option key={f.valor} value={f.valor}>{f.label}</option>)}
          </select>
        </label>
        <span style={{ color: '#666' }}>
          {total} encontrados{resumo && ` · ${resumo.mapeados} mapeados, ${resumo.pendentes} pendentes`}
        </span>
      </div>

      {products.isLoading && <p>Carregando…</p>}
      {products.isError && <p style={{ color: '#dc3545' }}>❌ {mensagemErro(products.error)}</p>}

      {products.data && (
        <>
          <table style={{ borderCollapse: 'collapse', width: '100%', fontSize: 14 }}>
            <thead><tr><th style={th}>Título</th><th style={th}>Status</th><th style={th}>Categoria no CA</th></tr></thead>
            <tbody>
              {products.data.items.map(p => <ProductRow key={p.eskolare_uid} produto={p} categorias={categorias.data ?? []} />)}
              {products.data.items.length === 0 && (
                <tr><td style={td} colSpan={3}>
                  {resumo?.total ? 'Nenhum produto com esses filtros.' : 'Nenhum produto. Clique em “Sincronizar Produtos”.'}
                </td></tr>
              )}
            </tbody>
          </table>
          <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginTop: 12 }}>
            <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>‹ Anterior</button>
            <span>Página {pagina} de {paginas}</span>
            <button disabled={pagina >= paginas} onClick={() => setOffset(offset + PAGE_SIZE)}>Próxima ›</button>
          </div>
        </>
      )}
    </div>
  );
}
