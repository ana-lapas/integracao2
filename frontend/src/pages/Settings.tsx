import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { mensagemErro } from '../lib/apiError';
import { CONTA_AZUL_CONFIG_KEY as KEY, CONTA_AZUL_STATUS_KEY } from '../hooks/useContaAzulStatus';
import type { ContaAzulConfiguracoes, OpcaoContaAzul } from '../types';

const ENDPOINT = '/api/v1/conta-azul/configuracoes';
const botao: React.CSSProperties = { padding: '10px 20px', color: 'white', border: 0, borderRadius: 4, cursor: 'pointer' };

interface CampoProps { label: string; valor: string; opcoes: OpcaoContaAzul[]; onChange: (id: string) => void; }

function CampoSelect({ label, valor, opcoes, onChange }: CampoProps) {
  // Valor salvo que não veio na lista (ex.: CA desconectado) continua visível, sem ser perdido
  const foraDaLista = valor !== '' && !opcoes.some(o => o.id === valor);
  return (
    <label style={{ display: 'block', marginBottom: 16 }}>
      <div style={{ marginBottom: 4, fontWeight: 600 }}>{label}</div>
      <select value={valor} onChange={(e) => onChange(e.target.value)} style={{ padding: 6, width: '100%' }}>
        <option value="">Selecione…</option>
        {foraDaLista && <option value={valor}>Atual ({valor})</option>}
        {opcoes.map(o => <option key={o.id} value={o.id}>{o.nome}</option>)}
      </select>
    </label>
  );
}

/** Conta financeira e categoria padrão usadas pelo sync do Conta Azul. */
export function SettingsPage() {
  const qc = useQueryClient();
  // null = usuário ainda não mexeu → vale o que está salvo no servidor
  const [contaEditada, setConta] = useState<string | null>(null);
  const [categoriaEditada, setCategoria] = useState<string | null>(null);

  const dados = useQuery({
    queryKey: [KEY],
    queryFn: async () => (await api.get<ContaAzulConfiguracoes>(ENDPOINT)).data,
  });
  const conta = contaEditada ?? dados.data?.config?.conta_financeira ?? '';
  const categoria = categoriaEditada ?? dados.data?.config?.categoria ?? '';

  const salvar = useMutation({
    mutationFn: () => api.post(ENDPOINT, { conta_financeira_id: conta, categoria_id: categoria }),
    onSuccess: async () => {
      qc.invalidateQueries({ queryKey: [CONTA_AZUL_STATUS_KEY] });
      await qc.invalidateQueries({ queryKey: [KEY] });
      setConta(null); setCategoria(null);
    },
  });
  const syncCategorias = useMutation({
    mutationFn: async () => (await api.post<{ atualizadas: number }>('/api/v1/conta-azul/sync-categorias')).data,
    onSuccess: () => [KEY, 'conta-azul-categorias'].forEach(k => qc.invalidateQueries({ queryKey: [k] })),
  });

  return (
    <div style={{ padding: 24, fontFamily: 'system-ui', maxWidth: 560 }}>
      <h1>⚙️ Configurações</h1>
      <h2 style={{ fontSize: 18 }}>Conta Azul</h2>

      {dados.isLoading && <p>Carregando…</p>}
      {dados.isError && <p style={{ color: '#dc3545' }}>❌ {mensagemErro(dados.error)}</p>}

      {dados.data && (
        <>
          {dados.data.aviso && (
            <p style={{ background: '#fff3cd', padding: 10, borderRadius: 4 }}>⚠️ Contas financeiras indisponíveis: {dados.data.aviso}</p>
          )}
          <form onSubmit={(e) => { e.preventDefault(); salvar.mutate(); }}>
            <CampoSelect label="Conta Financeira Padrão" valor={conta} opcoes={dados.data.contas} onChange={setConta} />
            <CampoSelect label="Categoria Padrão (Fallback)" valor={categoria} opcoes={dados.data.categorias} onChange={setCategoria} />
            <button type="submit" disabled={!conta || !categoria || salvar.isPending}
              style={{ ...botao, background: !conta || !categoria || salvar.isPending ? '#6c757d' : '#1f4e79' }}>
              {salvar.isPending ? 'Salvando…' : 'Salvar Configuração'}
            </button>
            {salvar.isSuccess && contaEditada === null && categoriaEditada === null && <span style={{ color: '#28a745', marginLeft: 12 }}>✅ Configuração salva</span>}
            {salvar.isError && <p style={{ color: '#dc3545' }}>❌ {mensagemErro(salvar.error)}</p>}
          </form>

          <hr style={{ margin: '24px 0', border: 0, borderTop: '1px solid #ddd' }} />
          <p style={{ color: '#666' }}>Atualiza a lista de categorias de receita usada aqui e na tela de Produtos.</p>
          <button onClick={() => syncCategorias.mutate()} disabled={syncCategorias.isPending}
            style={{ ...botao, background: syncCategorias.isPending ? '#6c757d' : '#28a745' }}>
            {syncCategorias.isPending ? '⏳ Sincronizando…' : '🔄 Sincronizar Categorias do CA'}
          </button>
          {syncCategorias.isSuccess && <span style={{ color: '#28a745', marginLeft: 12 }}>✅ {syncCategorias.data.atualizadas} categorias atualizadas</span>}
          {syncCategorias.isError && <p style={{ color: '#dc3545' }}>❌ {mensagemErro(syncCategorias.error)}</p>}
        </>
      )}
    </div>
  );
}
