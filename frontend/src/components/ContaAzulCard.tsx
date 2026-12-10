import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { SyncButton } from './SyncButton';
import { useSyncStreamMutation } from '../hooks/useSyncStreamMutation';
import { mensagemErro } from '../lib/apiError';
import {
  CONTA_AZUL_STATUS_KEY, SYNC_CONTA_AZUL_ENDPOINT, useConectarContaAzul, useContaAzulStatus, useDesconectarContaAzul,
} from '../hooks/useContaAzulStatus';

const INVALIDATE = [CONTA_AZUL_STATUS_KEY, 'orders', 'payments'];

const fmt = (iso: string | null) => (iso ? new Date(iso).toLocaleString('pt-BR') : '—');

/**
 * Card do Conta Azul no Dashboard: status da conexão, contagens de envio
 * e botão de sync (SSE). Trata o retorno do OAuth (?conta_azul=sucesso|erro).
 */
export function ContaAzulCard() {
  const qc = useQueryClient();
  const status = useContaAzulStatus();
  const conectar = useConectarContaAzul();
  const desconectar = useDesconectarContaAzul();
  const sync = useSyncStreamMutation(SYNC_CONTA_AZUL_ENDPOINT, INVALIDATE);
  const [params, setParams] = useSearchParams();
  // Volta do OAuth (?conta_azul=sucesso|erro): mensagem lida uma vez, na montagem
  const [aviso, setAviso] = useState(() => {
    const retorno = params.get('conta_azul');
    if (!retorno) return null;
    return retorno === 'sucesso' ? '✅ Conta Azul conectado.' : '❌ Falha ao conectar o Conta Azul. Tente novamente.';
  });

  // ...e então atualiza o status e limpa o parâmetro da URL
  useEffect(() => {
    if (!params.get('conta_azul')) return;
    qc.invalidateQueries({ queryKey: [CONTA_AZUL_STATUS_KEY] });
    params.delete('conta_azul');
    setParams(params, { replace: true });
  }, [params, setParams, qc]);

  const s = status.data;
  const producao = s?.ambiente === 'production';
  const ocupado = conectar.isPending || desconectar.isPending;
  const erroConexao = conectar.error ?? desconectar.error;

  const handleDesconectar = () => {
    if (!window.confirm('Desconectar a conta de teste do Conta Azul?')) return;
    setAviso(null);
    desconectar.mutate();
  };

  const podeSincronizar = !!s && s.config_ok && (s.conectado || s.dry_run);

  return (
    <div style={{ border: '1px solid #dee2e6', borderRadius: 8, padding: 16, maxWidth: 560 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
        <h2 style={{ margin: 0, fontSize: 18 }}>Conta Azul</h2>
        {s && (
          <span style={{ background: producao ? '#f8d7da' : '#d1ecf1', color: '#333', padding: '2px 8px', borderRadius: 4, fontSize: 12 }}>
            {producao ? 'Produção' : 'Conta de teste'}
          </span>
        )}
        {s?.dry_run && (
          <span style={{ background: '#fff3cd', color: '#856404', padding: '2px 8px', borderRadius: 4, fontSize: 12 }}
                title="CONTA_AZUL_DRY_RUN=true: nada é enviado ao Conta Azul">
            🧪 DRY_RUN
          </span>
        )}
      </div>

      {aviso && <p style={{ margin: '4px 0 8px' }}>{aviso}</p>}
      {status.isLoading && <p>Carregando…</p>}
      {status.isError && <p style={{ color: '#dc3545' }}>❌ Não foi possível ler o status do Conta Azul.</p>}

      {s && (
        <>
          <p style={{ margin: '4px 0' }}>
            <span title={s.conectado ? `Token até ${fmt(s.expira_em)} (renovado automaticamente)` : undefined}>
              {s.conectado ? '🟢 Conectado ao Conta Azul' : '🔴 Desconectado'}
            </span>
            {/* Produção não desconecta (credencial compartilhada com o Streamlit): só refaz o login */}
            {s.conectado && !producao ? (
              <button onClick={handleDesconectar} disabled={ocupado} style={{ marginLeft: 8 }}>
                {desconectar.isPending ? 'Desconectando…' : 'Desconectar'}
              </button>
            ) : (
              <button onClick={() => conectar.mutate()} disabled={ocupado} style={{ marginLeft: 8 }}>
                {s.conectado ? 'Reconectar' : 'Conectar Conta Azul'}
              </button>
            )}
          </p>
          {erroConexao && <p style={{ color: '#dc3545' }}>❌ {mensagemErro(erroConexao)}</p>}
          {!s.config_ok && <p style={{ color: '#dc3545' }}>⚠️ Conta financeira padrão não configurada. <Link to="/settings">Configurar</Link></p>}
          <p style={{ margin: '4px 0', fontSize: 14, color: '#495057' }}>
            Pedidos desde {new Date(s.data_corte + 'T00:00:00').toLocaleDateString('pt-BR')} ·
            Receitas: {s.enviados.receitas} enviadas, {s.pendentes.receitas} pendentes, {s.erros.receitas} com erro ·
            Baixas: {s.enviados.baixas} feitas, {s.pendentes.baixas} pendentes, {s.erros.baixas} com erro
            {s.verificar_manual > 0 && <strong> · ⚠️ {s.verificar_manual} para verificar manualmente</strong>}
          </p>
        </>
      )}

      {podeSincronizar && (
        <div style={{ marginTop: 12 }}>
          <SyncButton
            mutation={sync.mutation}
            progress={sync.progress}
            color="#0d6efd"
            label={s?.dry_run ? '🧪 Simular sincronização Conta Azul' : '🔄 Sincronizar Conta Azul'}
            successLabel={(d) =>
              `${d.dry_run ? '[simulação] ' : ''}${d.receitas ?? 0} receitas, ${d.baixas ?? 0} baixas, ` +
              `${d.erros} erros, ${d.sem_mapeamento ?? 0} sem categoria mapeada (${d.duracao_s}s)`}
          />
        </div>
      )}
    </div>
  );
}
