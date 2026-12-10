import { useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { LayoutDashboard } from 'lucide-react';
import { toast } from 'sonner';
import { FluxoCard } from '../components/FluxoCard';
import { Cabecalho } from '../components/ui';
import { CONTA_AZUL_CONFIG_KEY, CONTA_AZUL_STATUS_KEY } from '../hooks/useContaAzulStatus';
import { ui } from '../lib/estilos';

export function DashboardPage() {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();

  // Volta do login no Conta Azul (?conta_azul=sucesso|erro): avisa, atualiza o status e limpa a URL
  useEffect(() => {
    const retorno = params.get('conta_azul');
    if (!retorno) return;
    const opcoes = { id: 'oauth-conta-azul' };   // id fixo: o StrictMode roda o efeito 2×
    if (retorno === 'sucesso') toast.success('Conta Azul conectado!', opcoes);
    else toast.error('Falha ao conectar o Conta Azul. Tente novamente em Configurações.', opcoes);
    [CONTA_AZUL_STATUS_KEY, CONTA_AZUL_CONFIG_KEY].forEach(k => qc.invalidateQueries({ queryKey: [k] }));
    params.delete('conta_azul');
    setParams(params, { replace: true });
  }, [params, setParams, qc]);

  return (
    <div className={ui.pagina}>
      <Cabecalho icone={LayoutDashboard} titulo="Dashboard" descricao="Da venda na Eskolare até a receita no Conta Azul, em três passos." />
      <FluxoCard />
    </div>
  );
}
