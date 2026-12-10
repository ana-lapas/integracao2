import { BookOpenText, Landmark, Store } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import type { OrigemCliente } from '../types';
import type { Tom } from './tons';

/**
 * Identidade de cada sistema, igual em toda a plataforma. Sempre ícone + nome, nunca só a cor.
 * Eskolare = azul (botão de baixar) · Sophia = violeta · Conta Azul = verde (botão de enviar).
 */
export const SISTEMAS = {
  eskolare:   { nome: 'Eskolare',   tom: 'azul',    icone: Store },
  sophia:     { nome: 'Sophia',     tom: 'violeta', icone: BookOpenText },
  conta_azul: { nome: 'Conta Azul', tom: 'verde',   icone: Landmark },
} satisfies Record<string, { nome: string; tom: Tom; icone: LucideIcon }>;

export type Sistema = keyof typeof SISTEMAS;

/** Onde o responsável está cadastrado → sistemas a mostrar (todos vêm da Eskolare). */
export const SISTEMAS_DA_ORIGEM: Record<OrigemCliente, Sistema[]> = {
  sophia_conta_azul: ['sophia', 'conta_azul'],
  sophia: ['sophia'],
  conta_azul: ['conta_azul'],
  eskolare: ['eskolare'],
};
