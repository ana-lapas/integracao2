import { useState } from 'react';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Check, CircleCheck, CircleX, CreditCard, Database, Fingerprint, ReceiptText, Tags, Users } from 'lucide-react';
import { toast } from 'sonner';
import { BotaoBaixar, BotaoEnviar } from './BotoesSync';
import { EscolherPagamentos } from './EscolherPagamentos';
import { EsqueletoBloco } from './Esqueleto';
import { Botao, Progresso, SeloSistema } from './ui';
import { CONTA_AZUL_STATUS_KEY, SYNC_CONTA_AZUL_ENDPOINT, useContaAzulStatus, useDestinoEnvio } from '../hooks/useContaAzulStatus';
import { useBaixarTudo } from '../hooks/useSyncEskolare';
import { useSyncStreamMutation } from '../hooks/useSyncStreamMutation';
import { mensagemErro } from '../lib/apiError';
import { avisarEnvio, plural } from '../lib/envioResultado';
import { ui } from '../lib/estilos';
import type { Sistema } from '../lib/sistemas';

const REVISAR = [
  { to: '/customers', icone: Users, nome: 'Clientes', dica: 'conferir cadastros' },
  { to: '/identities', icone: Fingerprint, nome: 'Identidades', dica: 'confirmar quem é quem' },
  { to: '/orders', icone: ReceiptText, nome: 'Pedidos', dica: 'conferir itens e valores' },
  { to: '/payments', icone: CreditCard, nome: 'Pagamentos', dica: 'escolher ou ignorar' },
  { to: '/products', icone: Tags, nome: 'Produtos', dica: 'mapear categorias' },
];
const ENVIO_INVALIDA = [CONTA_AZUL_STATUS_KEY, 'orders', 'payments', 'customers'];

type Ponta = Sistema | 'banco';

const Origem = ({ ponta }: { ponta: Ponta }) => (ponta === 'banco'
  ? <span className="inline-flex items-center gap-1"><Database size={12} aria-hidden />Nosso banco</span>
  : <SeloSistema sistema={ponta} />);

function Passo({ n, cor, titulo, de, para, children }:
  { n: number; cor: string; titulo: string; de: Ponta; para?: Ponta; children: ReactNode }) {
  return (
    <li className="flex min-w-72 flex-1 flex-col rounded-xl bg-slate-50 p-5">
      <div className="mb-3 flex items-center gap-3">
        <span className={`flex size-8 shrink-0 items-center justify-center rounded-full text-sm font-semibold text-white ${cor}`}>{n}</span>
        <div>
          <h3 className="m-0 text-base font-semibold">{titulo}</h3>
          <div className="mt-0.5 flex items-center gap-1.5 text-xs text-slate-500">
            <Origem ponta={de} />{para && <><ArrowRight size={12} aria-label="para" /><Origem ponta={para} /></>}
          </div>
        </div>
      </div>
      {children}
    </li>
  );
}

function Baixar() {
  const { mutation, etapas, etapa, progress } = useBaixarTudo();
  const iniciar = () => mutation.mutate(undefined, {
    onSuccess: ({ erros }) => (erros
      ? toast.warning(`Dados da Eskolare atualizados, com ${plural(erros, 'erro', 'erros')}.`)
      : toast.success('Dados da Eskolare atualizados!')),
    onError: (e) => toast.error(e.message),
  });
  return (
    <>
      <p className={ui.texto}>Atualiza clientes, pedidos, pagamentos e produtos, nessa ordem. Nada é enviado ao Conta Azul.</p>
      <div className="mt-auto flex flex-col items-start gap-3">
        {mutation.isPending && <Progresso progress={progress} rotulo={`Etapa ${etapa + 1} de ${etapas.length}: sincronizando ${etapas[etapa].toLowerCase()} da Eskolare…`} />}
        {mutation.isSuccess && <span className="inline-flex items-center gap-1 text-sm text-emerald-700"><Check size={16} aria-hidden />Dados atualizados</span>}
        {mutation.isError && <span role="alert" className="text-sm text-red-700">{mutation.error.message}</span>}
        <BotaoBaixar pendente={mutation.isPending} fazendo="Sincronizando dados da Eskolare…" onClick={iniciar} />
      </div>
    </>
  );
}

function Enviar() {
  const status = useContaAzulStatus();
  const { mutation, progress } = useSyncStreamMutation(SYNC_CONTA_AZUL_ENDPOINT, ENVIO_INVALIDA);
  const destino = useDestinoEnvio();
  const [escolhendo, setEscolhendo] = useState(false);
  const s = status.data;
  if (status.isError) return <p className={ui.erro}>Não foi possível ler o status: {mensagemErro(status.error)}</p>;
  if (!s) return <EsqueletoBloco rotulo="Contando os pedidos a enviar…" linhas={5} />;

  const pronto = s.config_ok && (s.conectado || s.dry_run);
  const iniciar = () => {
    const pendentes = plural(s.pendentes, 'pendente', 'pendentes');
    const erros = s.erros ? ` e ${s.erros} com erro` : '';
    const fora = (s.aguardando_identidade ? `; ${s.aguardando_identidade} sem identidade confirmada ficam de fora` : '')
      + (s.aguardando_escolha ? `; ${s.aguardando_escolha} esperando a escolha do pagamento ficam de fora` : '');
    const alvo = `TODOS os pedidos (${pendentes}${erros}${fora})`;
    if (!window.confirm(s.dry_run ? `Simular o envio de ${alvo}? Nada será gravado no Conta Azul.` : `Enviar ${alvo} para ${destino}?\n\nAs entradas são criadas em aberto. A baixa é feita por você no Conta Azul.\nPode levar vários minutos. Fechar a página pausa o envio; clicar de novo continua de onde parou.`)) return;
    mutation.mutate(undefined, {
      onSuccess: (d) => avisarEnvio(d, plural(d.receitas ?? 0, 'entrada', 'entradas'), d.receitas !== 1, true),
      onError: (e) => toast.error(`Falha no envio: ${e.message}`),
    });
  };
  const d = mutation.data;

  return (
    <>
      <div className="mb-3 flex items-center gap-2 text-sm">
        {s.conectado
          ? <><CircleCheck size={16} className="text-emerald-600" aria-hidden />Conectado: {destino}</>
          : <><CircleX size={16} className="text-red-500" aria-hidden />Desconectado. <Link to="/settings" className={ui.link}>Conectar</Link></>}
      </div>
      {!s.config_ok && <p className={ui.aviso}>Falta a conta financeira padrão. <Link to="/settings" className={ui.link}>Configurar</Link></p>}
      <dl className="mt-0 mb-3 grid grid-cols-3 gap-2 text-sm">
        {([['Pendentes', s.pendentes], ['Enviados', s.enviados], ['Com erro', s.erros]] as const).map(([rotulo, n]) => (
          <div key={rotulo} className="rounded-xl bg-white px-3 py-2 shadow-sm">
            <dt className="text-xs text-slate-500">{rotulo}</dt>
            <dd className={`m-0 text-lg font-semibold tabular-nums ${rotulo === 'Com erro' && n ? 'text-red-700' : ''}`}>{n}</dd>
          </div>
        ))}
      </dl>
      {s.aguardando_identidade > 0 && (
        <p className={ui.aviso}>
          {plural(s.aguardando_identidade, 'pedido aguarda', 'pedidos aguardam')} a <Link to="/identities" className={ui.link}>confirmação da identidade</Link> e não {s.aguardando_identidade === 1 ? 'será enviado' : 'serão enviados'}.
        </p>
      )}
      {s.aguardando_escolha > 0 && (
        <div className={`${ui.aviso} flex flex-wrap items-center justify-between gap-2`}>
          <span>{plural(s.aguardando_escolha, 'pedido tem', 'pedidos têm')} mais de um pagamento. Escolha quais criar.</span>
          <Botao className="h-8! px-3! text-xs!" onClick={() => setEscolhendo(true)}>Escolher pagamentos</Botao>
        </div>
      )}
      {escolhendo && <EscolherPagamentos onClose={() => setEscolhendo(false)} />}
      {s.verificar_manual > 0 && <p className={ui.aviso}>{s.verificar_manual} para verificar manualmente no Conta Azul.</p>}
      <p className="mt-0 mb-4 text-xs text-slate-500">
        Cria as entradas <strong>em aberto</strong>, uma por parcela. A baixa é feita por você no Conta Azul. Vale para pedidos desde {new Date(s.data_corte + 'T00:00:00').toLocaleDateString('pt-BR')}. Para escolher, use{' '}
        <Link to="/payments" className={ui.link}>Pagamentos</Link>.
      </p>
      <div className="mt-auto flex flex-col items-start gap-3">
        {mutation.isPending && <Progresso progress={progress} rotulo={s.dry_run ? 'Simulando o envio…' : 'Criando entradas no Conta Azul…'} />}
        {d && !mutation.isPending && (
          <span role="status" className="text-sm text-slate-600">
            {d.dry_run && 'Simulação: '}{plural(d.receitas ?? 0, 'entrada criada', 'entradas criadas')} em aberto, {plural(d.erros, 'erro', 'erros')}, {d.sem_mapeamento ?? 0} sem categoria mapeada
            {!!d.aguardando_identidade && `, ${d.aguardando_identidade} aguardando identidade`}.
          </span>
        )}
        <BotaoEnviar dryRun={s.dry_run} pendente={mutation.isPending} disabled={!pronto} onClick={iniciar} />
      </div>
    </>
  );
}

/** Guia do trabalho em 3 passos: Eskolare → banco → Conta Azul. O passo 3 só cria entradas em aberto (RN-02). */
export function FluxoCard() {
  return (
    <section className={ui.card}>
      <h2 className={ui.h2}>Como funciona o fluxo</h2>
      <p className={ui.texto}>Os dados vêm da Eskolare, ficam no nosso banco para revisão e só depois vão para o Conta Azul.</p>
      <ol className="m-0 flex list-none flex-wrap gap-4 p-0">
        <Passo n={1} cor="bg-blue-600" titulo="Baixar dados do Eskolare" de="eskolare" para="banco"><Baixar /></Passo>
        <Passo n={2} cor="bg-slate-500" titulo="Revisar e ajustar" de="banco">
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {REVISAR.map(({ to, icone: Icone, nome, dica }) => (
              <li key={to}>
                <Link to={to} className="flex items-center gap-3 rounded-xl bg-white px-3 py-2.5 text-sm text-slate-700 no-underline shadow-sm transition-colors duration-150 hover:bg-slate-100">
                  <Icone size={16} className="text-slate-400" aria-hidden />
                  <span><strong className="font-medium">{nome}</strong> <span className="text-slate-500">· {dica}</span></span>
                  <ArrowRight size={14} className="ml-auto text-slate-400" aria-hidden />
                </Link>
              </li>
            ))}
          </ul>
        </Passo>
        <Passo n={3} cor="bg-emerald-600" titulo="Enviar para o financeiro" de="banco" para="conta_azul"><Enviar /></Passo>
      </ol>
    </section>
  );
}
