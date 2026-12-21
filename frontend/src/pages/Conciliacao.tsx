import { Scale } from 'lucide-react';
import { BarraFiltros, CampoBusca } from '../components/BarraFiltros';
import { SyncEskolare } from '../components/BotoesSync';
import { ConfirmarAcao } from '../components/conciliacao/ConfirmarAcao';
import { PagamentoGrupo } from '../components/conciliacao/PagamentoGrupo';
import { PagamentoPainel } from '../components/conciliacao/PagamentoPainel';
import { EsqueletoTabela } from '../components/Esqueleto';
import { FaixaKpis } from '../components/FaixaKpis';
import { Botao, Cabecalho, Chip, Paginacao, Progresso, Tabela } from '../components/ui';
import { useAcoesConciliacao } from '../hooks/useAcoesConciliacao';
import { PAGE_SIZE, useConciliacao } from '../hooks/useConciliacao';
import { useSyncTransacoes } from '../hooks/useSyncEskolare';
import { mensagemErro } from '../lib/apiError';
import { BATCH_STATUS, CA, COLUNAS, RECON } from '../lib/conciliacao';
import { ui } from '../lib/estilos';
import { kpis } from '../lib/kpis';

const alternar = (lista: string[], v: string) => (lista.includes(v) ? lista.filter(x => x !== v) : [...lista, v]);

/**
 * Conciliação Eskolare em 3 níveis, sem repetir informação:
 * cabeçalho = pagamento (1×) · linha = parcela (unidade de ação) · expansão = transações (só se pedir).
 */
export function ConciliacaoPage() {
  const c = useConciliacao();
  const sync = useSyncTransacoes();
  const acoes = useAcoesConciliacao();
  const { data, isLoading, isError, error, isPlaceholderData, refetch } = c.lista;
  const { recon, batch, ca, pagina } = c.filtros;
  const filtrando = !!(c.filtros.busca || recon.length || batch.length || ca.length);

  return (
    <div className={ui.pagina}>
      <Cabecalho icone={Scale} titulo="Conciliação Eskolare"
        descricao="Cada pagamento com as parcelas que a Eskolare liquidou. Linhas que não batem já abrem com as transações.">
        <SyncEskolare oQue="transações" mutation={sync.mutation} progress={sync.progress}
          resumo={d => `${d.total} transações processadas, ${d.inseridos} gravadas, ${d.erros} erros.`} />
      </Cabecalho>

      <BarraFiltros total={data?.total} ativo={filtrando} onLimpar={() => { c.setTexto(''); c.mudar({ busca: '', recon: [], batch: [], ca: [] }); }}
        kpis={<div className="flex flex-col gap-1">
          <FaixaKpis total={data?.total_sem_filtro} rotuloTotal="Pagamentos" ativos={recon}
            onAlternar={v => c.mudar({ recon: alternar(recon, v) })} onTotal={() => c.mudar({ recon: [] })}
            itens={kpis(RECON, data?.kpis, recon)} />
          <FaixaKpis total={data?.total_parcelas} rotuloTotal="Parcelas no Conta Azul" ativos={ca}
            onAlternar={v => c.mudar({ ca: alternar(ca, v) })} onTotal={() => c.mudar({ ca: [] })}
            itens={kpis(CA, data?.kpis_ca, ca)}>
            {acoes.enviando && <Progresso progress={acoes.progress} rotulo="Enviando ao Conta Azul…" />}
          </FaixaKpis>
        </div>}>
        <CampoBusca valor={c.texto} placeholder="pagamento, pedido, batch, responsável ou produto" onChange={c.setTexto} />
        <span className="text-[13px] text-slate-500">Na Eskolare:</span>
        {Object.entries(BATCH_STATUS).map(([valor, { label }]) => (
          <Chip key={valor} ativo={batch.includes(valor)} onClick={() => c.mudar({ batch: alternar(batch, valor) })}>{label}</Chip>
        ))}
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
                <th className={ui.th}>Parcela</th><th className={ui.th}>Batch</th>
                <th className={`${ui.th} text-right!`}>Bruto</th>
                <th className={`${ui.th} text-right!`} title="Comissão + antecipação">Taxa</th>
                <th className={`${ui.th} text-right!`}>Líquido</th>
                <th className={ui.th}>Na Eskolare</th><th className={ui.th}>Conta Azul</th><th className={ui.th}>Conciliação</th>
              </tr>
            </thead>
            {data.results.map(pg => (
              <PagamentoGrupo key={pg.payment_uid} pg={pg} recolhido={c.recolhidos.has(pg.payment_uid)} onRecolher={c.alternarGrupo}
                onAbrirPainel={c.setSelecionado} estaAberta={c.estaAberta} onAlternarParcela={c.alternarParcela}
                ocupadas={acoes.ocupadas} onAcao={acoes.acionar} onEnviarPedido={acoes.enviarPedido} enviando={acoes.enviando} />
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
