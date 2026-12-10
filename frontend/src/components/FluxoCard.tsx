import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Check, CircleCheck, CircleX, CreditCard, Database, Fingerprint, GraduationCap, Landmark, ReceiptText, Tags, Users } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { toast } from 'sonner';
import { BotaoBaixar, BotaoEnviar } from './BotoesSync';
import { Progresso } from './ui';
import { CONTA_AZUL_STATUS_KEY, SYNC_CONTA_AZUL_ENDPOINT, useContaAzulStatus, useDestinoEnvio } from '../hooks/useContaAzulStatus';
import { useBaixarTudo } from '../hooks/useSyncEskolare';
import { useSyncStreamMutation } from '../hooks/useSyncStreamMutation';
import { mensagemErro } from '../lib/apiError';
import { avisarEnvio, plural } from '../lib/envioResultado';
import { ui } from '../lib/estilos';

const REVISAR = [
  { to: '/customers', icone: Users, nome: 'Clientes', dica: 'conferir cadastros' },
  { to: '/identities', icone: Fingerprint, nome: 'Identidades', dica: 'confirmar quem é quem' },
  { to: '/orders', icone: ReceiptText, nome: 'Pedidos', dica: 'conferir itens e valores' },
  { to: '/payments', icone: CreditCard, nome: 'Pagamentos', dica: 'escolher ou ignorar' },
  { to: '/products', icone: Tags, nome: 'Produtos', dica: 'mapear categorias' },
];
const ENVIO_INVALIDA = [CONTA_AZUL_STATUS_KEY, 'orders', 'payments', 'customers'];

function Passo({ n, cor, titulo, de, para, children }:
  { n: number; cor: string; titulo: string; de: [LucideIcon, string]; para?: [LucideIcon, string]; children: ReactNode }) {
  const Sistema = ([Icone, nome]: [LucideIcon, string]) => <span className="inline-flex items-center gap-1"><Icone size={14} aria-hidden />{nome}</span>;
  return (
    <li className="flex min-w-72 flex-1 flex-col rounded-xl bg-slate-50 p-5">
      <div className="mb-3 flex items-center gap-3">
        <span className={`flex size-8 shrink-0 items-center justify-center rounded-full text-sm font-semibold text-white ${cor}`}>{n}</span>
        <div>
          <h3 className="m-0 text-base font-semibold">{titulo}</h3>
          <div className="flex items-center gap-1.5 text-xs text-slate-500">
            {Sistema(de)}{para && <><ArrowRight size={12} aria-label="para" />{Sistema(para)}</>}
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
        {mutation.isPending && <Progresso progress={progress} rotulo={`Etapa ${etapa + 1} de ${etapas.length}: ${etapas[etapa]}`} />}
        {mutation.isSuccess && <span className="inline-flex items-center gap-1 text-sm text-emerald-700"><Check size={16} aria-hidden />Dados atualizados</span>}
        {mutation.isError && <span role="alert" className="text-sm text-red-700">{mutation.error.message}</span>}
        <BotaoBaixar pendente={mutation.isPending} onClick={iniciar} />
      </div>
    </>
  );
}

function Enviar() {
  const status = useContaAzulStatus();
  const { mutation, progress } = useSyncStreamMutation(SYNC_CONTA_AZUL_ENDPOINT, ENVIO_INVALIDA);
  const destino = useDestinoEnvio();
  const s = status.data;
  if (status.isError) return <p className={ui.erro}>Não foi possível ler o status: {mensagemErro(status.error)}</p>;
  if (!s) return <p className={ui.texto}>Carregando…</p>;

  const pronto = s.config_ok && (s.conectado || s.dry_run);
  const iniciar = () => {
    const receitas = plural(s.pendentes.receitas, 'receita pendente', 'receitas pendentes');
    const erros = s.erros.receitas ? ` e ${s.erros.receitas} com erro` : '';
    const fora = s.aguardando_identidade ? `; ${s.aguardando_identidade} sem identidade confirmada ficam de fora` : '';
    const alvo = `TODOS os pedidos (${receitas}${erros}${fora})`;
    if (!window.confirm(s.dry_run ? `Simular o envio de ${alvo}? Nada será gravado no Conta Azul.` : `Enviar ${alvo} para ${destino}?\n\nPode levar dezenas de minutos. Fechar a página pausa o envio; clicar de novo continua de onde parou.`)) return;
    mutation.mutate(undefined, {
      onSuccess: (d) => avisarEnvio(d, `${plural(d.receitas ?? 0, 'receita', 'receitas')} e ${plural(d.baixas ?? 0, 'baixa', 'baixas')}`, true),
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
      <table className="mb-3 w-full border-collapse text-sm">
        <thead><tr className="text-left text-xs text-slate-500"><th className="font-medium" /><th className="font-medium">Pendentes</th><th className="font-medium">Enviadas</th><th className="font-medium">Com erro</th></tr></thead>
        <tbody>
          {(['receitas', 'baixas'] as const).map(k => (
            <tr key={k}><td className="py-0.5 capitalize">{k}</td><td>{s.pendentes[k]}</td><td>{s.enviados[k]}</td><td className={s.erros[k] ? 'font-semibold text-red-700' : ''}>{s.erros[k]}</td></tr>
          ))}
        </tbody>
      </table>
      {s.aguardando_identidade > 0 && (
        <p className={ui.aviso}>
          {plural(s.aguardando_identidade, 'pedido aguarda', 'pedidos aguardam')} a <Link to="/identities" className={ui.link}>confirmação da identidade</Link> e não {s.aguardando_identidade === 1 ? 'será enviado' : 'serão enviados'}.
        </p>
      )}
      {s.verificar_manual > 0 && <p className={ui.aviso}>{s.verificar_manual} para verificar manualmente no Conta Azul.</p>}
      <p className="mt-0 mb-4 text-xs text-slate-500">
        Envia todos os pendentes de pedidos desde {new Date(s.data_corte + 'T00:00:00').toLocaleDateString('pt-BR')}. Para escolher, use{' '}
        <Link to="/payments" className={ui.link}>Pagamentos</Link>.
      </p>
      <div className="mt-auto flex flex-col items-start gap-3">
        {mutation.isPending && <Progresso progress={progress} rotulo={s.dry_run ? 'Simulando' : 'Enviando'} />}
        {d && !mutation.isPending && (
          <span role="status" className="text-sm text-slate-600">
            {d.dry_run && 'Simulação: '}{d.receitas ?? 0} receitas, {d.baixas ?? 0} baixas, {d.erros} erros, {d.sem_mapeamento ?? 0} sem categoria mapeada
            {!!d.aguardando_identidade && `, ${d.aguardando_identidade} aguardando identidade`}.
          </span>
        )}
        <BotaoEnviar dryRun={s.dry_run} pendente={mutation.isPending} disabled={!pronto} onClick={iniciar} />
      </div>
    </>
  );
}

/** Guia do trabalho em 3 passos: Eskolare → banco → Conta Azul. */
export function FluxoCard() {
  return (
    <section className={ui.card}>
      <h2 className={ui.h2}>Como funciona o fluxo</h2>
      <p className={ui.texto}>Os dados vêm da Eskolare, ficam no nosso banco para revisão e só depois vão para o Conta Azul.</p>
      <ol className="m-0 flex list-none flex-wrap gap-4 p-0">
        <Passo n={1} cor="bg-blue-600" titulo="Baixar dados do Eskolare" de={[GraduationCap, 'Eskolare']} para={[Database, 'Nosso banco']}><Baixar /></Passo>
        <Passo n={2} cor="bg-slate-500" titulo="Revisar e ajustar" de={[Database, 'Nosso banco']}>
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {REVISAR.map(({ to, icone: Icone, nome, dica }) => (
              <li key={to}>
                <Link to={to} className="flex items-center gap-3 rounded-xl bg-white px-3 py-2.5 text-sm text-slate-700 no-underline shadow-sm hover:bg-blue-50">
                  <Icone size={16} className="text-slate-400" aria-hidden />
                  <span><strong className="font-medium">{nome}</strong> <span className="text-slate-500">· {dica}</span></span>
                  <ArrowRight size={14} className="ml-auto text-slate-400" aria-hidden />
                </Link>
              </li>
            ))}
          </ul>
        </Passo>
        <Passo n={3} cor="bg-emerald-600" titulo="Enviar para o financeiro" de={[Database, 'Nosso banco']} para={[Landmark, 'Conta Azul']}><Enviar /></Passo>
      </ol>
    </section>
  );
}
