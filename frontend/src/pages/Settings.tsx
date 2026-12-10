import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Settings } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '../lib/api';
import { BotaoBaixar } from '../components/BotoesSync';
import { ConexaoContaAzul } from '../components/ConexaoContaAzul';
import { EsqueletoBloco } from '../components/Esqueleto';
import { Botao, Cabecalho } from '../components/ui';
import { mensagemErro } from '../lib/apiError';
import { ui } from '../lib/estilos';
import { CONTA_AZUL_CONFIG_KEY as KEY, CONTA_AZUL_STATUS_KEY } from '../hooks/useContaAzulStatus';
import type { ContaAzulConfiguracoes, OpcaoContaAzul } from '../types';

const ENDPOINT = '/api/v1/conta-azul/configuracoes';

interface CampoProps { label: string; ajuda: string; valor: string; opcoes: OpcaoContaAzul[]; onChange: (id: string) => void; }

function CampoSelect({ label, ajuda, valor, opcoes, onChange }: CampoProps) {
  // Valor salvo que não veio na lista (ex.: CA desconectado) continua visível, sem ser perdido
  const foraDaLista = valor !== '' && !opcoes.some(o => o.id === valor);
  return (
    <label className="mb-4 block text-sm font-medium">
      {label}
      <select value={valor} onChange={(e) => onChange(e.target.value)} className={`${ui.input} mt-1 w-full cursor-pointer`}>
        <option value="">Selecione…</option>
        {foraDaLista && <option value={valor}>Atual ({valor})</option>}
        {opcoes.map(o => <option key={o.id} value={o.id}>{o.nome}</option>)}
      </select>
      <span className="mt-1 block text-xs font-normal text-slate-500">{ajuda}</span>
    </label>
  );
}

/** Conexão com o Conta Azul: login, categorias e padrões usados no envio. */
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
      toast.success('Configuração salva.');
      qc.invalidateQueries({ queryKey: [CONTA_AZUL_STATUS_KEY] });
      await qc.invalidateQueries({ queryKey: [KEY] });
      setConta(null); setCategoria(null);
    },
    onError: (e) => toast.error(`Não foi possível salvar: ${mensagemErro(e)}`),
  });
  const syncCategorias = useMutation({
    mutationFn: async () => (await api.post<{ atualizadas: number }>('/api/v1/conta-azul/sync-categorias')).data,
    onSuccess: (d) => {
      toast.success(`${d.atualizadas} categorias atualizadas.`);
      [KEY, 'conta-azul-categorias'].forEach(k => qc.invalidateQueries({ queryKey: [k] }));
    },
    onError: (e) => toast.error(`Não foi possível sincronizar as categorias: ${mensagemErro(e)}`),
  });

  return (
    <div className={`${ui.pagina} max-w-3xl!`}>
      <Cabecalho icone={Settings} titulo="Conexão com o Conta Azul"
        descricao="Configure aqui a conta do Conta Azul que recebe as receitas. Siga os três blocos na ordem." />

      <div className="flex flex-col gap-5">
        <ConexaoContaAzul />

        <section className={ui.card}>
          <h2 className={ui.h2}>2. Categorias</h2>
          <p className={ui.texto}>Traz do Conta Azul as categorias de receita usadas abaixo e na tela de Produtos.</p>
          <BotaoBaixar pendente={syncCategorias.isPending} fazendo="Buscando categorias no Conta Azul…" onClick={() => syncCategorias.mutate()}>Sincronizar Categorias do CA</BotaoBaixar>
        </section>

        <section className={ui.card}>
          <h2 className={ui.h2}>3. Padrões do envio</h2>
          <p className={ui.texto}>Usados em todas as receitas enviadas.</p>
          {dados.isLoading && <EsqueletoBloco rotulo="Buscando as contas financeiras no Conta Azul…" />}
          {dados.isError && <p className={ui.erro}>{mensagemErro(dados.error)}</p>}
          {dados.data?.aviso && <p className={ui.aviso}>Contas financeiras indisponíveis: {dados.data.aviso}</p>}
          {dados.data && (
            <form onSubmit={(e) => { e.preventDefault(); salvar.mutate(); }}>
              <CampoSelect label="Conta Financeira Padrão" ajuda="Conta em que as receitas são lançadas."
                valor={conta} opcoes={dados.data.contas} onChange={setConta} />
              <CampoSelect label="Categoria Padrão (Fallback)" ajuda="Usada quando o item mais caro do pedido não tem categoria mapeada."
                valor={categoria} opcoes={dados.data.categorias} onChange={setCategoria} />
              <Botao type="submit" tom="azul" disabled={!conta || !categoria || salvar.isPending}>
                {salvar.isPending ? 'Salvando…' : 'Salvar Configuração'}
              </Botao>
            </form>
          )}
        </section>
      </div>
    </div>
  );
}
