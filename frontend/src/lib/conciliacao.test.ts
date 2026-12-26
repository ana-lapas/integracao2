import { describe, expect, it } from 'vitest';
import { agruparParcelas, resumoProgresso } from './conciliacao';
import type { EstadoConciliacao, ParcelaConciliacao } from '../types';

/** Parcela como vem da API (padrão: sacada, baixada, valores do SPL-46FJ8XV). */
function parcela(n: number, extra: Partial<ParcelaConciliacao> = {}): ParcelaConciliacao {
  return {
    batch_uid: 'b-46fj8xv', installment: n, batch_number: 'SPL-46FJ8XV', batch_status: 'WITHDRAWN',
    gross_amount: '527.98', commission_amount: '23.76', anticipation_amount: '0', net_amount: '504.22',
    conta_azul_baixa_id: `bx${n}`, data_saque: '2026-06-02T19:02:54Z', withdrawal_code: 'WTD-55RDKC5',
    data_liquidacao: `2026-${String(n + 2).padStart(2, '0')}-27T20:38:21Z`, recon_status: 'OK',
    ca_status: 'BAIXADO', ca_motivo: null, ca_acao: null, job_id: null, estado: 'CONCLUIDO', ...extra,
  };
}

/** 12x real: 1-6 a R$ 527,98, 7-12 a R$ 527,97; 1-9 sacadas/baixadas, 10 disponível, 11-12 pendentes. */
function dozeVezes(): ParcelaConciliacao[] {
  return Array.from({ length: 12 }, (_, i) => {
    const n = i + 1;
    const centavo = n >= 7 ? { gross_amount: '527.97', net_amount: '504.21' } : {};
    const saque = n >= 4 && n <= 6 ? { withdrawal_code: 'WTD-64XVC6K', data_saque: '2026-07-16T18:41:01Z' }
      : n >= 7 && n <= 9 ? { withdrawal_code: 'WTD-55RDFL9', data_saque: '2026-12-01T13:28:28Z' } : {};
    if (n === 10) return parcela(n, { ...centavo, batch_status: 'AVAILABLE', ca_status: 'EM_ABERTO', estado: 'AGUARDANDO_SAQUE',
      conta_azul_baixa_id: null, withdrawal_code: null, data_saque: null });
    if (n > 10) return parcela(n, { ...centavo, batch_status: 'PENDING', ca_status: 'EM_ABERTO', estado: 'AGUARDANDO_LIBERACAO',
      conta_azul_baixa_id: null, withdrawal_code: null, data_saque: null });
    return parcela(n, { ...centavo, ...saque });
  });
}

describe('agruparParcelas', () => {
  it('12x com 9 concluídas + 1 disponível + 2 pendentes vira 3 grupos', () => {
    const grupos = agruparParcelas(dozeVezes(), 12);
    expect(grupos.map(g => g.rotulo)).toEqual(['1/12–9/12', '10/12', '11/12–12/12']);
    expect(grupos.map(g => g.estado)).toEqual(['CONCLUIDO', 'AGUARDANDO_SAQUE', 'AGUARDANDO_LIBERACAO']);
  });

  it('tolera 1 centavo: mostra o valor da maioria e explica a diferença', () => {
    const [g] = agruparParcelas(dozeVezes(), 12);
    expect(g.bruto).toBe(527.98);                         // 6 parcelas a 527,98 contra 3 a 527,97
    expect(g.diferencas[0]).toContain('Parcelas 7/12–9/12');
    expect(g.diferencas[0]).toContain('527,97');
  });

  it('diferença maior que 1 centavo separa o grupo', () => {
    const ps = [parcela(1), parcela(2, { gross_amount: '527.90', net_amount: '504.14' }), parcela(3)];
    expect(agruparParcelas(ps, 3).map(g => g.rotulo)).toEqual(['1/3', '2/3', '3/3']);
  });

  it('estado, situação no CA, batch ou buraco na sequência separam o grupo', () => {
    const ps = [
      parcela(1), parcela(2, { estado: 'PRONTO_BAIXA', ca_status: 'EM_ABERTO', ca_acao: 'baixar' }),
      parcela(3, { batch_number: 'SPL-OUTRO' }), parcela(5),
    ];
    expect(agruparParcelas(ps, 6).map(g => g.rotulo)).toEqual(['1/6', '2/6', '3/6', '5/6']);
  });

  it('parcelas fora de ordem são ordenadas antes de agrupar', () => {
    expect(agruparParcelas([parcela(3), parcela(1), parcela(2)], 3).map(g => g.rotulo)).toEqual(['1/3–3/3']);
  });

  it('junta os saques distintos e os intervalos de datas', () => {
    const [g] = agruparParcelas(dozeVezes(), 12);
    expect(g.saques).toEqual(['WTD-55RDKC5', 'WTD-64XVC6K', 'WTD-55RDFL9']);
    expect(g.dataSaque).toEqual({ de: '2026-06-02T19:02:54Z', ate: '2026-12-01T13:28:28Z' });
    expect(g.liquidacao.de).toBe('2026-03-27T20:38:21Z');
    expect(g.liquidacao.ate).toBe('2026-11-27T20:38:21Z');
    const [, disponivel] = agruparParcelas(dozeVezes(), 12);
    expect(disponivel.saques).toEqual([]);
    expect(disponivel.dataSaque).toEqual({ de: null, ate: null });
  });

  it('a chave é estável (batch + 1ª parcela) e o batch aparece 1×', () => {
    const [g] = agruparParcelas(dozeVezes(), 12);
    expect(g.chave).toBe('b-46fj8xv:1');
    expect(g.batch_number).toBe('SPL-46FJ8XV');
  });

  it('sem parcelas: nenhum grupo', () => {
    expect(agruparParcelas([], 1)).toEqual([]);
  });
});

describe('resumoProgresso', () => {
  it('na ordem de prioridade, com singular e plural', () => {
    const progresso: Partial<Record<EstadoConciliacao, number>> = { CONCLUIDO: 9, AGUARDANDO_SAQUE: 1, ERRO_CA: 2 };
    expect(resumoProgresso(progresso).map(r => r.texto)).toEqual(['2 com erro', '1 aguardando saque', '9 concluídas']);
    expect(resumoProgresso({ CONCLUIDO: 1 })[0].texto).toBe('1 concluída');
  });

  it('estados com zero não aparecem', () => {
    expect(resumoProgresso({ CONCLUIDO: 0, PRONTO_BAIXA: 3 }).map(r => r.estado)).toEqual(['PRONTO_BAIXA']);
  });
});
