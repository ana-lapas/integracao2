import { Badge } from '../ui';
import { RECON } from '../../lib/conciliacao';
import type { ReconStatus } from '../../types';

/** Badge da conciliação (pagamento e parcela). Estornado é âmbar, não vermelho: é estorno legítimo. */
export function ReconBadge({ status }: { status: ReconStatus }) {
  const r = RECON[status] ?? { label: status, tom: 'cinza' as const, dica: '' };
  return <Badge tom={r.tom} title={r.dica}>{r.label}</Badge>;
}
