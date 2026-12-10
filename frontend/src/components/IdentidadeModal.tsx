import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { TriangleAlert } from 'lucide-react';
import { api } from '../lib/api';
import { mensagemErro } from '../lib/apiError';
import { ui } from '../lib/estilos';
import { MOTIVOS, ORIGEM_LABEL, SITUACOES, idRegistro, membros, unicos } from '../lib/identidade';
import { fmtCPF, fmtData } from '../lib/orderStatus';
import { useFecharPainel } from '../lib/painel';
import { IDENTIDADES_KEY, useConfirmarIdentidades, useDesfazerIdentidade } from '../hooks/useIdentidades';
import { EsqueletoBloco } from './Esqueleto';
import { Badge, Botao, Painel, SeloSistema } from './ui';
import type { ContatoContaAzul, EscolhaContato, NomePadrao, Pessoa, RegistroPessoa } from '../types';

export interface AlvoIdentidade { origem: 'payments' | 'orders' | 'customers'; uid: string; }
type PessoaAberta = Pessoa & { nome_padrao: NomePadrao };

const ESPERA_MS = 400;
const MIN_LETRAS = 3;

/** Valor que só muda depois de ESPERA_MS parado (evita 1 chamada por tecla/clique). */
function useAssentado<T>(valor: T): T {
  const [v, setV] = useState(valor);
  useEffect(() => { const t = setTimeout(() => setV(valor), ESPERA_MS); return () => clearTimeout(t); }, [valor]);
  return v;
}

function Bloco({ titulo, ajuda, children }: { titulo: string; ajuda?: ReactNode; children: ReactNode }) {
  return (
    <fieldset className="m-0 mb-5 min-w-0 border-0 p-0">
      <legend className="p-0 text-sm font-semibold">{titulo}</legend>
      {ajuda && <p className="mt-0.5 mb-2 text-xs text-slate-500">{ajuda}</p>}
      <div className="mt-2 flex flex-col gap-2">{children}</div>
    </fieldset>
  );
}

const opcao = (ativa: boolean, alerta = false) =>
  `flex cursor-pointer items-start gap-3 rounded-lg px-3 py-2.5 text-sm transition-colors duration-150 ${alerta ? 'bg-red-50' : ativa ? 'bg-blue-50' : 'bg-slate-50 hover:bg-slate-100'}`;

function Dados({ cpf, emails, extra, alerta }: { cpf: string; emails: string[]; extra?: string; alerta?: boolean }) {
  return (
    <span className="block text-xs text-slate-500 tabular-nums">
      <span className={alerta ? 'font-semibold text-red-700' : ''}>CPF {cpf}</span>
      {emails.length > 0 && <> · {emails.join(', ')}</>}{extra && <> · {extra}</>}
    </span>
  );
}

function Registro({ r, base, marcado, onToggle }: { r: RegistroPessoa; base: boolean; marcado: boolean; onToggle: () => void }) {
  return (
    <label className={opcao(marcado, r.cpf_diferente)}>
      <input type="checkbox" className="mt-1" checked={marcado} disabled={base} onChange={onToggle} />
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-1.5">
          <strong className="font-medium">{r.nomes.join(' / ') || '(sem nome)'}</strong>
          <SeloSistema sistema={r.origem} />
          {r.motivos.map(m => <Badge key={m} tom="cinza" ponto={false}>{MOTIVOS[m]}</Badge>)}
          {r.cpf_diferente && <Badge tom="vermelho">CPF diferente</Badge>}
        </span>
        <Dados cpf={r.cpfs.map(fmtCPF).join(' / ') || 'não informado'} emails={r.emails} alerta={r.cpf_diferente}
          extra={r.alunos.length ? `responsável por ${r.alunos.join(', ')}` : undefined} />
        {r.identidade && <span className="block text-xs text-amber-700">Já faz parte da identidade de {r.identidade.nome}. Unir junta as duas.</span>}
        {!marcado && r.motivos.includes('cpf_igual') && (
          <span className="block text-xs text-amber-700">Mesmo CPF: o Conta Azul não aceita dois contatos com o mesmo CPF.</span>
        )}
      </span>
    </label>
  );
}

function Contato({ registros, cpf, escolha, onChange }: { registros: RegistroPessoa[]; cpf: string | null; escolha: EscolhaContato; onChange: (c: EscolhaContato) => void }) {
  const [busca, setBusca] = useState('');
  const termo = useAssentado(busca.trim());
  const chave = useAssentado(registros.map(idRegistro).sort().join('|'));
  const sugeridos = useQuery({
    queryKey: ['identidade-contatos', chave],
    queryFn: async ({ signal }) => (await api.post<ContatoContaAzul[]>('/api/v1/identidades/contatos-ca', { membros: membros(registros) }, { signal })).data,
    retry: false, placeholderData: keepPreviousData,
  });
  const livres = useQuery({
    queryKey: ['conta-azul-contatos', termo],
    queryFn: async ({ signal }) => (await api.get<ContatoContaAzul[]>('/api/v1/conta-azul/contatos', { params: { search: termo }, signal })).data,
    enabled: termo.length >= MIN_LETRAS, retry: false,
  });

  const lista = [...(sugeridos.data ?? [])];
  (termo.length >= MIN_LETRAS ? livres.data ?? [] : []).forEach(c => { if (!lista.some(x => x.id === c.id)) lista.push(c); });
  if (escolha.modo === 'usar' && escolha.id && !lista.some(c => c.id === escolha.id)) {
    lista.unshift({ id: escolha.id, nome: escolha.nome ?? escolha.id, cpf: null, emails: [], ativo: true });
  }
  // Compara com o CPF escolhido, não com todos os dos registros
  const difere = (c: ContatoContaAzul) => !!cpf && !!c.cpf && c.cpf !== cpf;
  const erro = sugeridos.error ?? livres.error;

  return (
    <Bloco titulo="Contato no Conta Azul" ajuda="Contatos existentes recebem só o que falta (e-mails novos e CPF vazio). Nada é apagado.">
      {erro && <p className={ui.erro}>{mensagemErro(erro)}</p>}
      {sugeridos.isFetching && <span className="text-xs text-slate-500">Procurando contatos parecidos no Conta Azul…</span>}
      <label className={opcao(escolha.modo === 'auto')}>
        <input type="radio" name="contato" className="mt-1" checked={escolha.modo === 'auto'} onChange={() => onChange({ modo: 'auto', id: null, nome: null })} />
        <span>Decidir no envio
          <span className="block text-xs text-slate-500">Usa o contato de CPF idêntico; se não houver nenhum parecido, cria. Na dúvida, para e pede revisão.</span>
        </span>
      </label>
      {lista.map(c => (
        <label key={c.id} className={opcao(escolha.id === c.id, difere(c))}>
          <input type="radio" name="contato" className="mt-1" checked={escolha.modo === 'usar' && escolha.id === c.id}
            onChange={() => onChange({ modo: 'usar', id: c.id, nome: c.nome })} />
          <span className="min-w-0 flex-1">
            <span className="flex flex-wrap items-center gap-1.5">
              <span>Usar <strong className="font-medium">{c.nome}</strong></span>
              {c.motivos?.map(m => <Badge key={m} tom="cinza" ponto={false}>{MOTIVOS[m]}</Badge>)}
              {difere(c) && <Badge tom="vermelho">CPF diferente</Badge>}
              {!c.ativo && <Badge tom="ambar">Inativo</Badge>}
            </span>
            <Dados cpf={c.cpf ? fmtCPF(c.cpf) : 'não informado'} emails={c.emails} alerta={difere(c)} />
          </span>
        </label>
      ))}
      <label className={opcao(escolha.modo === 'criar')}>
        <input type="radio" name="contato" className="mt-1" checked={escolha.modo === 'criar'} onChange={() => onChange({ modo: 'criar', id: null, nome: null })} />
        <span>Criar um contato novo
          <span className="block text-xs text-slate-500">Mesmo havendo parecidos. Se já existir um com o mesmo CPF, ele será usado.</span>
        </span>
      </label>
      <input type="search" aria-label="Buscar outro contato no Conta Azul" className={`${ui.input} w-full`} maxLength={100}
        placeholder="Buscar outro contato por nome ou CPF" value={busca} onChange={e => setBusca(e.target.value)} />
      {termo.length >= MIN_LETRAS && livres.data?.length === 0 && <span className="text-xs text-slate-500">Nenhum contato encontrado.</span>}
    </Bloco>
  );
}

function Formulario({ p }: { p: PessoaAberta }) {
  const fechar = useFecharPainel();
  const confirmar = useConfirmarIdentidades();
  const desfazer = useDesfazerIdentidade();
  const [marcados, setMarcados] = useState(() => new Set(p.registros.filter(r => r.marcado).map(idRegistro)));
  const [nomeEscolhido, setNome] = useState(p.nome);
  const [cpfEscolhido, setCpf] = useState(p.identidade ? p.cpf : null);
  const [contato, setContato] = useState(p.contato);

  // Registro de outra identidade entra ou sai junto com os companheiros dela
  const alternar = (r: RegistroPessoa) => setMarcados(m => {
    const novo = new Set(m);
    const grupo = r.identidade ? p.registros.filter(x => x.identidade?.id === r.identidade?.id) : [r];
    grupo.forEach(x => (m.has(idRegistro(r)) ? novo.delete(idRegistro(x)) : novo.add(idRegistro(x))));
    return novo;
  });

  const sel = p.registros.filter(r => marcados.has(idRegistro(r)));
  const nomes = sel.flatMap(r => r.nomes.map(nome => ({ nome, origem: r.origem })))
    .filter((n, i, t) => t.findIndex(x => x.nome === n.nome) === i);
  const doPadrao = nomes.filter(n => n.origem === p.nome_padrao);
  const nome = nomes.some(n => n.nome === nomeEscolhido) ? nomeEscolhido
    : [...(doPadrao.length ? doPadrao : nomes)].sort((a, b) => b.nome.length - a.nome.length)[0]?.nome ?? null;
  const cpfs = unicos(sel.flatMap(r => r.cpfs));
  const conflito = cpfs.length > 1;   // RN-07: obriga a escolher o CPF
  const cpf = !conflito ? cpfs[0] ?? null : cpfs.includes(cpfEscolhido ?? '') ? cpfEscolhido : null;
  const ocupado = confirmar.isPending || desfazer.isPending;

  const salvar = () => nome && confirmar.mutate(
    [{ id: p.identidade?.id ?? null, membros: membros(sel), nome, cpf, cpf_confirmado: conflito && !!cpf, contato }], { onSuccess: fechar });
  const handleDesfazer = () => {
    if (p.identidade && window.confirm('Desfazer esta identidade? Os pedidos pendentes voltam a esperar confirmação. O que já está no Conta Azul não muda.')) {
      desfazer.mutate(p.identidade.id, { onSuccess: fechar });
    }
  };

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <Badge tom={SITUACOES[p.situacao].tom}>{SITUACOES[p.situacao].label}</Badge>
        {p.identidade ? `por ${p.identidade.confirmado_por ?? '—'} em ${fmtData(p.identidade.atualizado_em)}` : SITUACOES[p.situacao].dica}
      </div>

      <Bloco titulo="Quais registros são a mesma pessoa?" ajuda="O sistema só sugere. Marque apenas os que você reconhece.">
        {p.registros.map(r => (
          <Registro key={idRegistro(r)} r={r} base={r.origem === 'eskolare' && r.chave === p.base} marcado={marcados.has(idRegistro(r))} onToggle={() => alternar(r)} />
        ))}
      </Bloco>

      {conflito && (
        <div role="alert" className="mb-5 rounded-xl border-2 border-solid border-red-300 bg-red-50 p-4">
          <strong className="flex items-center gap-2 text-sm text-red-700"><TriangleAlert size={18} aria-hidden />Os registros marcados têm CPFs diferentes</strong>
          <p className="mt-1 mb-2 text-xs text-red-700">Podem ser pessoas diferentes. Se for mesmo a mesma pessoa, escolha o CPF correto:</p>
          {cpfs.map(c => (
            <label key={c} className="flex cursor-pointer items-center gap-2 py-1 text-sm">
              <input type="radio" name="cpf" checked={cpf === c} onChange={() => setCpf(c)} />
              <strong>{fmtCPF(c)}</strong>
              <span className="text-xs text-slate-600">{unicos(sel.filter(r => r.cpfs.includes(c)).map(r => `${r.nomes[0] ?? 'sem nome'} (${ORIGEM_LABEL[r.origem]})`)).join(', ')}</span>
            </label>
          ))}
        </div>
      )}

      <Bloco titulo="Nome do contato">
        {nomes.map(n => (
          <label key={n.nome} className={opcao(nome === n.nome)}>
            <input type="radio" name="nome" className="mt-1" checked={nome === n.nome} onChange={() => setNome(n.nome)} />
            <span>{n.nome} <span className="text-xs text-slate-500">({ORIGEM_LABEL[n.origem]})</span></span>
          </label>
        ))}
        <span className="text-xs text-slate-500">
          CPF: <strong>{cpf ? fmtCPF(cpf) : conflito ? 'escolha acima' : 'não informado'}</strong> · E-mails guardados: <strong>{unicos(sel.flatMap(r => r.emails)).join(', ') || 'nenhum'}</strong>
        </span>
      </Bloco>

      <Contato registros={sel} cpf={cpf} escolha={contato} onChange={setContato} />

      <div className="sticky -bottom-6 -mx-6 -mb-6 flex justify-end gap-2 bg-white px-6 py-4 shadow-[0_-4px_12px_rgba(0,0,0,.06)]">
        {p.identidade && <Botao className="mr-auto" disabled={ocupado} onClick={handleDesfazer}>Desfazer</Botao>}
        <Botao tom="discreto" onClick={fechar}>Cancelar</Botao>
        <Botao tom="azul" disabled={!nome || (conflito && !cpf) || ocupado} onClick={salvar}>
          {confirmar.isPending ? 'Salvando…' : p.identidade ? 'Salvar alterações' : 'Confirmar identidade'}
        </Botao>
      </div>
    </>
  );
}

/** Revisão de uma pessoa, aberta em Identidades, Clientes, Pedidos e Pagamentos. RN-07: a decisão é sempre do usuário. */
export function IdentidadeModal({ alvo, onClose }: { alvo: AlvoIdentidade; onClose: () => void }) {
  const pessoa = useQuery({
    queryKey: [IDENTIDADES_KEY, alvo.origem, alvo.uid],
    queryFn: async () => (await api.get<PessoaAberta>(`/api/v1/identidades/${alvo.origem}/${alvo.uid}`)).data,
    staleTime: 0, gcTime: 0, refetchOnReconnect: false,
  });
  return (
    <Painel titulo="Revisar identidade" rotulo="Revisar identidade" onClose={onClose}>
      {pessoa.isLoading && <EsqueletoBloco rotulo="Comparando cadastros da Eskolare e do Sophia…" linhas={8} />}
      {pessoa.isError && <p className={ui.erro}>{mensagemErro(pessoa.error)}</p>}
      {pessoa.data && <Formulario p={pessoa.data} />}
    </Painel>
  );
}
