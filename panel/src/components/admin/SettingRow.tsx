import type { LucideIcon } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { InfoTip, Tooltip } from "../ui/Tooltip";

/** Bloco de uma página da Configuração: título e linhas de ajuste. */
export function Card({ title, sub, children, aside }: { title: string; sub?: ReactNode; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="rounded-xl border border-line bg-sheet">
      <header className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-5 py-3">
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold">{title}</h3>
          {sub && <p className="text-[13px] text-muted">{sub}</p>}
        </div>
        {aside}
      </header>
      <div className="divide-y divide-line/70">{children}</div>
    </section>
  );
}

/** Selo de valor diferente do arquivo, com o valor do arquivo na dica. */
export function ChangedBadge({ fileValue }: { fileValue?: string }) {
  return (
    <Tooltip content={`No arquivo de configuração: ${fileValue || "vazio"}. Salve para gravar; “Restaurar padrão” volta ao arquivo.`}>
      <span className="cursor-help whitespace-nowrap rounded bg-blueprint-soft px-1.5 text-[11px] font-semibold text-blueprint">alterado no portal</span>
    </Tooltip>
  );
}

/** Uma linha de ajuste: nome, explicação e o campo à direita. */
export function Row({ icon: Icon, label, hint, tip, changed, fileValue, note, children }: {
  icon?: LucideIcon; label: string; hint?: ReactNode; tip?: string; changed?: boolean; fileValue?: string; note?: ReactNode; children: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 px-5 py-3">
      <div className="min-w-56 flex-1">
        <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
          {Icon && <Icon size={15} className="shrink-0 text-muted" aria-hidden />}{label}
          {tip && <InfoTip text={tip} size={12} />}
          {changed && <ChangedBadge fileValue={fileValue} />}
        </div>
        {hint && <p className="text-[13px] text-muted">{hint}</p>}
        {note}
      </div>
      {children}
    </div>
  );
}

const show = (v: number | null) => (v === null ? "" : String(v).replace(".", ","));
/** "1,25" ou "1.25" → 1.25; vazio ou texto → null. */
export const parseNumber = (t: string): number | null => {
  const s = t.trim().replace(",", ".");
  return s && /^-?\d*\.?\d+$|^-?\d+\.$/.test(s) ? Number(s) : null;
};

/**
 * Campo numérico que aceita vírgula. O texto digitado fica como está enquanto a pessoa edita; só um número válido e
 * dentro do limite vai para o rascunho, e ao sair do campo um valor recusado volta ao último que valia.
 */
export function NumberField({ value, onChange, label, unit, min, max, integer, changed, allowEmpty, placeholder, width = "w-24" }: {
  value: number | null; onChange: (v: number | null) => void; label: string; unit?: string; min?: number; max?: number; integer?: boolean;
  changed?: boolean; allowEmpty?: boolean; placeholder?: string; width?: string;
}) {
  const [text, setText] = useState(show(value));
  const [focused, setFocused] = useState(false);
  useEffect(() => { if (!focused) setText(show(value)); }, [value, focused]);
  const check = (t: string): string => {
    if (!t.trim()) return allowEmpty ? "" : "Informe um número";
    const n = parseNumber(t);
    if (n === null) return "Use só números (ex.: 1,25)";
    if (integer && !Number.isInteger(n)) return "Use um número inteiro";
    if (min !== undefined && n < min) return `Mínimo ${show(min)}`;
    if (max !== undefined && n > max) return `Máximo ${show(max)}`;
    return "";
  };
  const problem = focused ? check(text) : "";
  return (
    <span className="flex flex-col items-end">
      <span className="flex items-center gap-1.5 whitespace-nowrap">
        <input inputMode={integer ? "numeric" : "decimal"} value={focused ? text : show(value)} aria-label={label} aria-invalid={!!problem} placeholder={placeholder}
          onFocus={(e) => { setText(show(value)); setFocused(true); e.target.select(); }}
          onChange={(e) => { setText(e.target.value); if (!check(e.target.value)) onChange(e.target.value.trim() ? parseNumber(e.target.value) : null); }}
          onBlur={() => setFocused(false)}
          className={`${width} rounded-md border px-2 py-1 text-right text-sm tabular-nums outline-none focus:border-blueprint ${problem ? "border-bad bg-[#fbefed]" : changed ? "border-warn bg-[#fdf6e4]" : "border-line bg-sheet"}`} />
        {unit !== undefined && <span className="min-w-8 text-[12px] text-muted">{unit}</span>}
      </span>
      {problem && <span role="alert" className="text-[12px] text-bad">{problem}</span>}
    </span>
  );
}

export const selectClass = (changed?: boolean) => `max-w-full rounded-md border px-2 py-1.5 text-sm ${changed ? "border-warn bg-[#fdf6e4]" : "border-line bg-sheet"}`;
export const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
/** Número como aparece na tela (vírgula decimal). */
export const numText = show;
