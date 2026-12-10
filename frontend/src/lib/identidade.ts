import type { IdentidadeIn, MotivoSemelhanca, NomePadrao, Pessoa, RegistroPessoa, SituacaoIdentidade } from '../types';
import type { Tom } from './tons';

// RN-07 (backend/app/services/conta_azul/__init__.py): o sistema sugere, o usuário decide

export const MOTIVOS: Record<MotivoSemelhanca, string> = {
  cpf_igual: 'CPF igual', nome_igual: 'Nome igual', nome_parecido: 'Nome parecido',
  email_igual: 'E-mail igual', email_parecido: 'E-mail parecido', mesma_identidade: 'Mesma identidade',
};

export const SITUACOES: Record<SituacaoIdentidade, { label: string; tom: Tom; dica: string }> = {
  cpf_diferente:   { label: 'CPF diferente',   tom: 'vermelho', dica: 'Há registro parecido com outro CPF: escolha qual usar' },
  analisar:        { label: 'Analisar',        tom: 'ambar', dica: 'Há registros parecidos por nome ou e-mail' },
  cpf_igual:       { label: 'CPF igual',       tom: 'azul', dica: 'Todos os registros parecidos têm o mesmo CPF' },
  sem_semelhantes: { label: 'Sem semelhantes', tom: 'cinza', dica: 'Nenhum outro registro parecido' },
  confirmada:      { label: 'Confirmada',      tom: 'verde', dica: 'Você já confirmou esta pessoa' },
};

export const ORIGEM_LABEL: Record<NomePadrao, string> = { eskolare: 'Eskolare', sophia: 'Sophia' };

export const idRegistro = (r: Pick<RegistroPessoa, 'origem' | 'chave'>) => `${r.origem}:${r.chave}`;
export const unicos = <T,>(xs: T[]) => [...new Set(xs)];
export const membros = (rs: RegistroPessoa[]) => rs.map(({ origem, chave }) => ({ origem, chave }));

/** Confirmação em lote: exatamente os registros já marcados que a tela mostrou. */
export const itemDoLote = (p: Pessoa): IdentidadeIn => ({
  id: null, membros: membros(p.registros.filter(r => r.marcado)), nome: p.nome ?? '', cpf: p.cpf, cpf_confirmado: false, contato: p.contato,
});

/** RN-07: CPF diferente exige escolha, só pela revisão individual. */
export const podeIrNoLote = (p: Pessoa) => !!p.nome && !['confirmada', 'cpf_diferente'].includes(p.situacao);
