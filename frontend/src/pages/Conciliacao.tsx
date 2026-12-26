import { Scale } from 'lucide-react';
import { BarraFiltros, CampoBusca } from '../components/BarraFiltros';
import { SyncEskolare } from '../components/BotoesSync';
import { ConfirmarAcao } from '../components/conciliacao/ConfirmarAcao';
import { PagamentoGrupo } from '../components/conciliacao/PagamentoGrupo';
import { PagamentoPainel } from '../components/conciliacao/PagamentoPainel';
import { EsqueletoTabela } from '../components/Esqueleto';
import { FaixaKpis } from '../components/FaixaKpis';
import { Botao, Cabecalho, Paginacao, Progresso, Tabela } from '../components/ui';
import { useAcoesConciliacao } from '../hooks/useAcoesConciliacao';
import { PAGE_SIZE, useConciliacao } from '../hooks/useConciliacao';
import { useSyncTransacoes } from '../hooks/useSyncEskolare';
import { mensagemErro } from '../lib/apiError';
import { BATCH_STATUS, CA, COLUNAS, ESTADO, RECON } from '../lib/conciliacao';
import { ui } from '../lib/estilos';
import { kpis } from '../lib/kpis';

const alternar = (lista: string[], v: string) => (lista.includes(v) ? lista.filter(x => x !== v) : [...lista, v]);

/** Filtros que vêm de links antigos (`?ca=`, `?recon=`, `?batch=`): continuam valendo e aparecem aqui. */
function filtrosDoLink(ca: string[], recon: string[], batch: string[]): string[] {
  return [
    ...ca.map(v => `Conta Azul: ${CA[v as keyof typeof CA]?.label ?? v}`),
    ...recon.map(v => `Valores: ${RECON[v as keyof typeof RECON]?.label ?? v}`),
    ...batch.map(v => `Eskolare: ${BATCH_STATUS[v]?.label ?? v}`),
  ];
}

/**
 * Conciliação Eskolare em 3 níveis, sem repetir informação:
 * cabeçalho = pagamento (1×, com progresso) · linha = grupo de parcelas iguais (1 situação, 1 botão)
 * · expansão = parcelas e transações (buscadas só ao abrir). Problemas e ações vêm primeiro.
 */
export function ConciliacaoPage() {
  const c = useConciliacao();
  const sync = useSyncTransacoes();
  const acoes = useAcoesConciliacao();
  const { data, isLoading, isError, error, isPlaceholderData, refetch } = c.lista;
  const { recon, batch, ca, estado, pagina } = c.filtros;
  const doLink = filtrosDoLink(ca, recon, batch);
  const filtrando = !!(c.filtros.busca || estado.length || doLink.length);

  return (
    <div className={ui.pagina}>
      <Cabecalho icone={Scale} titulo="Conciliação Eskolare"
        descricao="Cada pagamento com as parcelas agrupadas por situação. O que precisa de ação aparece primeiro.">
        <SyncEskolare oQue="transações" mutation={sync.mutation} progress={sync.progress}
          resumo={d => `${d.total} transações processadas, ${d.inseridos} gravadas, ${d.erros} erros.`} />
      </Cabecalho>

      <BarraFiltros total={data?.total} ativo={filtrando}
        onLimpar={() => { c.setTexto(''); c.mudar({ busca: '', recon: [], batch: [], ca: [], estado: [] }); }}
        kpis={<FaixaKpis total={data?.total_parcelas} rotuloTotal="Parcelas" ativos={estado}
          onAlternar={v => c.mudar({ estado: alternar(estado, v) })} onTotal={() => c.mudar({ estado: [] })}
          itens={kpis(ESTADO, data?.kpis_estado, estado)}>
          {acoes.enviando && <Progresso progress={acoes.progress} rotulo="Criando a entrada no Conta Azul…" />}
        </FaixaKpis>}>
        <CampoBusca valor={c.texto} placeholder="pagamento, pedido, batch, responsável ou produto" onChange={c.setTexto} />
        {doLink.length > 0 && <span className="text-[13px] text-slate-500">Filtro do link: {doLink.join(' · ')}</span>}
      </BarraFiltros>

      {isLoading && <EsqueletoTabela colunas={COLUNAS} rotulo="Carregando a conciliação…" />}
      {isError && !data && (
        <p className={`${ui.erro} flex items-center gap-3`} role="alert">
          {mensagemErro(error)}
          <Botao className="h-8!" onClick={() => refetch()}>Tentar de novo</Botao>
        </p>
      )}

      {data && (
        <>
          <Tabela atualizando={isPlaceholderData}>
            <thead>
              <tr>
                <th className={ui.th}><span className="sr-only">Expandir</span></th>
                <th className={ui.th}>Parcelas</th><th className={ui.th}>Batch</th>
                <th className={`${ui.th} text-right!`}>Bruto</th>
                <th className={`${ui.th} text-right!`} title="Comissão + antecipação">Taxa</th>
                <th className={`${ui.th} text-right!`}>Líquido</th>
                <th className={ui.th} title="Quando a Eskolare liquidou a venda">Liquidação</th>
                <th className={ui.th} title="Quando o dinheiro caiu na conta da escola">Saque</th>
                <th className={ui.th}>Situação / Próximo passo</th>
              </tr>
            </thead>
            {data.results.map(pg => (
              <PagamentoGrupo key={pg.payment_uid} pg={pg} recolhido={c.recolhidos.has(pg.payment_uid)} onRecolher={c.alternarPagamento}
                onAbrirPainel={c.setSelecionado} estaAberto={c.estaAberto} onAlternarLinha={c.alternarLinha}
                ocupadas={acoes.ocupadas} onAcao={acoes.acionarGrupo} onEnviarPedido={acoes.enviarPedido} enviando={acoes.enviando} />
            ))}
            {data.results.length === 0 && (
              <tbody><tr><td className={ui.td} colSpan={COLUNAS}>
                {data.total_sem_filtro
                  ? 'Nenhum pagamento com esses filtros. Use “Limpar filtros” para ver todos.'
                  : 'Nenhum pagamento para conciliar. Clique em “Sincronizar Eskolare” para trazer as transações.'}
              </td></tr></tbody>
            )}
          </Tabela>
          <Paginacao offset={(pagina - 1) * PAGE_SIZE} total={data.total} tamanho={PAGE_SIZE}
            onChange={offset => c.mudar({ pagina: offset / PAGE_SIZE + 1 })} />
        </>
      )}

      {acoes.pedido && <ConfirmarAcao pedido={acoes.pedido} destino={acoes.destino} dryRun={acoes.dryRun}
        onConfirmar={() => void acoes.confirmar()} onCancelar={acoes.cancelar} />}
      {c.selecionado && <PagamentoPainel code={c.selecionado} onClose={() => c.setSelecionado(null)} />}
    </div>
  );
}
