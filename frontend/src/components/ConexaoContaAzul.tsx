import { CircleCheck, CircleX, Link2, Unplug } from 'lucide-react';
import { toast } from 'sonner';
import { EsqueletoBloco } from './Esqueleto';
import { Badge, Botao, SeloSistema } from './ui';
import { useConectarContaAzul, useContaAzulStatus, useDesconectarContaAzul, useEmpresaContaAzul } from '../hooks/useContaAzulStatus';
import { mensagemErro } from '../lib/apiError';
import { ui } from '../lib/estilos';
import { fmtData } from '../lib/orderStatus';

/** Bloco de conexão (OAuth) da tela Configurações. O login do CA volta para o Dashboard, que mostra o resultado. */
export function ConexaoContaAzul() {
  const status = useContaAzulStatus();
  const conectar = useConectarContaAzul();
  const desconectar = useDesconectarContaAzul();
  const empresa = useEmpresaContaAzul().data;
  const s = status.data;
  const producao = s?.ambiente === 'production';
  const ocupado = conectar.isPending || desconectar.isPending;

  const handleConectar = () => conectar.mutate(undefined, { onError: (e) => toast.error(`Não foi possível conectar: ${mensagemErro(e)}`) });
  const handleDesconectar = () => {
    if (!window.confirm('Desconectar a conta de teste do Conta Azul?')) return;
    desconectar.mutate(undefined, {
      onSuccess: () => toast.success('Conta Azul desconectado.'),
      onError: (e) => toast.error(`Não foi possível desconectar: ${mensagemErro(e)}`),
    });
  };

  return (
    <section className={ui.card}>
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <h2 className={`${ui.h2} mb-0!`}>1. Conexão</h2>
        <SeloSistema sistema="conta_azul" />
        {s && <Badge tom={producao ? 'vermelho' : 'cinza'}>{producao ? 'Produção' : 'Conta de teste'}</Badge>}
        {s?.dry_run && <Badge tom="ambar">Simulação ligada</Badge>}
      </div>
      <p className={ui.texto}>Autorize o sistema a criar contatos e receitas na sua conta do Conta Azul.</p>

      {status.isLoading && <EsqueletoBloco rotulo="Verificando a conexão com o Conta Azul…" linhas={1} />}
      {status.isError && <p className={ui.erro}>Não foi possível ler o status: {mensagemErro(status.error)}</p>}
      {s && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="inline-flex items-center gap-2 text-sm font-medium"
            title={s.conectado ? `Token até ${fmtData(s.expira_em)} (renovado automaticamente)` : undefined}>
            {s.conectado
              ? <><CircleCheck size={18} className="text-emerald-600" aria-hidden />Conectado ao Conta Azul{empresa && `: ${empresa.nome}`}</>
              : <><CircleX size={18} className="text-red-500" aria-hidden />Desconectado</>}
          </span>
          {/* Produção não desconecta (credencial compartilhada com o Streamlit): só refaz o login */}
          {s.conectado && !producao
            ? <Botao icone={Unplug} onClick={handleDesconectar} disabled={ocupado}>{desconectar.isPending ? 'Desconectando…' : 'Desconectar'}</Botao>
            : <Botao tom="verde" icone={Link2} onClick={handleConectar} disabled={ocupado}>{s.conectado ? 'Reconectar' : 'Conectar Conta Azul'}</Botao>}
        </div>
      )}
    </section>
  );
}
