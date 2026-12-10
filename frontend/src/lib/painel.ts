import { createContext, useContext } from 'react';

/** Fecha o painel com a animação de saída. Usar dentro de <Painel>, no lugar do onClose do pai. */
export const PainelContext = createContext<() => void>(() => {});
export const useFecharPainel = () => useContext(PainelContext);
