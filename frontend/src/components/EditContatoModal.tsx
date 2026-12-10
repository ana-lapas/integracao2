import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { api } from '../lib/api';
import { mensagemErro } from '../lib/apiError';
import { ui } from '../lib/estilos';
import { Campo } from './OrderDetails';
import { Botao, Painel } from './ui';
import type { ContatoContaAzul, ContatoVinculado } from '../types';

export interface AlvoContato { origem: 'payments' | 'orders' | 'customers'; uid: string; }

const KEY = 'contato-vinculado';
const MIN_LETRAS = 3;
const ESPERA_MS = 400;

/** Vincula o cliente da Eskolare a um contato existente do Conta Azul. */
export function EditContatoModal({ alvo, onClose }: { alvo: AlvoContato; onClose: () => void }) {
  const qc = useQueryClient();
  const endpoint = `/api/v1/conta-azul/${alvo.origem}/${alvo.uid}/contato`;
  const [busca, setBusca] = useState('');
  const [termo, setTermo] = useState('');            // busca "assentada": só ela vai para a API
  const [escolhido, setEscolhido] = useState<ContatoContaAzul | null>(null);

  useEffect(() => {
    const t = setTimeout(() => setTermo(busca.trim()), ESPERA_MS);
    return () => clearTimeout(t);
  }, [busca]);

  const atual = useQuery({
    queryKey: [KEY, alvo.origem, alvo.uid],
    queryFn: async () => (await api.get<ContatoVinculado>(endpoint)).data,
  });
  const contatos = useQuery({
    queryKey: ['conta-azul-contatos', termo],
    queryFn: async ({ signal }) =>
      (await api.get<ContatoContaAzul[]>('/api/v1/conta-azul/contatos', { params: { search: termo }, signal })).data,
    enabled: termo.length >= MIN_LETRAS && !escolhido,
    retry: false,
  });

  // null = remover o vínculo. Invalida todos: vale para os outros registros do mesmo cliente
  const salvar = useMutation<unknown, Error, ContatoContaAzul | null>({
    mutationFn: (c) => (c ? api.put(endpoint, { contato_id: c.id, contato_nome: c.nome }) : api.delete(endpoint)),
    onSuccess: (_, c) => {
      toast.success(c ? `Vínculo salvo com ${c.nome}.` : 'Vínculo removido. O contato volta a ser automático.');
      [KEY, 'customers'].forEach(k => qc.invalidateQueries({ queryKey: [k] }));
      onClose();
    },
    onError: (e) => toast.error(`Não foi possível salvar o vínculo: ${mensagemErro(e)}`),
  });

  const digitado = busca.trim();
  const aberto = !escolhido && digitado.length >= MIN_LETRAS;
  const buscando = digitado !== termo || contatos.isFetching;
  const vinculo = atual.data?.vinculo;

  return (
    <Painel modo="modal" titulo="Editar contato" rotulo="Editar contato no Conta Azul" onClose={onClose}>
      {atual.isLoading && <p>Carregando…</p>}
      {atual.isError && <p className={ui.erro}>{mensagemErro(atual.error)}</p>}

      {atual.data && (
        <>
          <div className="mb-4 rounded-xl bg-slate-50 p-3">
            <Campo label="Cliente na Eskolare"><strong>{atual.data.customer_name ?? '—'}</strong></Campo>
            <Campo label="E-mail">{atual.data.customer_email}</Campo>
            <Campo label="Contato no Conta Azul">
              {vinculo ? <strong>{vinculo.nome ?? vinculo.id}</strong> : 'automático (pelo nome)'}
            </Campo>
          </div>

          <label className="mb-1 block text-sm font-medium" htmlFor="busca-contato">Buscar contato no Conta Azul</label>
          <div className="relative">
            <input id="busca-contato" autoFocus autoComplete="off" maxLength={100} className={`${ui.input} w-full`}
              placeholder={`Digite ao menos ${MIN_LETRAS} letras`} value={escolhido?.nome ?? busca}
              onChange={e => { setEscolhido(null); setBusca(e.target.value); }} />
            {aberto && (
              <div className="mt-1 max-h-56 overflow-y-auto rounded-xl border border-slate-200 bg-white text-sm shadow-lg">
                {buscando && <p className="m-0 px-3 py-2 text-slate-500">Buscando…</p>}
                {!buscando && contatos.isError && <p className="m-0 px-3 py-2 text-red-700">{mensagemErro(contatos.error)}</p>}
                {!buscando && contatos.data?.length === 0 && <p className="m-0 px-3 py-2 text-slate-500">Nenhum contato encontrado.</p>}
                {!buscando && contatos.data?.map(c => (
                  <button key={c.id} type="button" onClick={() => setEscolhido(c)}
                    className="block w-full cursor-pointer border-0 bg-transparent px-3 py-2 text-left font-sans text-sm hover:bg-slate-50 focus:bg-slate-50">
                    {c.nome}
                    <span className="block text-xs text-slate-500">{[c.documento, c.email].filter(Boolean).join(' · ')}</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <p className="my-3 text-xs text-slate-500">
            O vínculo vale para todos os pedidos deste cliente. Receitas já criadas no Conta Azul não mudam.
          </p>

          <div className="flex justify-end gap-2">
            {vinculo && (
              <Botao className="mr-auto" disabled={salvar.isPending} onClick={() => salvar.mutate(null)}>Remover vínculo</Botao>
            )}
            <Botao onClick={onClose}>Cancelar</Botao>
            <Botao tom="azul" disabled={!escolhido || salvar.isPending} onClick={() => salvar.mutate(escolhido)}>
              {salvar.isPending ? 'Salvando…' : 'Salvar Vínculo'}
            </Botao>
          </div>
        </>
      )}
    </Painel>
  );
}
