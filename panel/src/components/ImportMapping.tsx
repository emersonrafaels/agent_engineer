import { AlertTriangle, ArrowRight, ChevronDown, ChevronRight, CircleCheck, CircleX, Loader2 } from "lucide-react";
import { useState } from "react";
import type { ImportField, ImportInspection, ImportMappingInput } from "../api";
import { InfoTip } from "./ui/Tooltip";

interface Props {
  found: ImportInspection;
  /** conferindo o último ajuste no servidor */
  checking: boolean;
  disabled: boolean;
  change: (m: ImportMappingInput) => void;
}

const control = "w-full rounded-md border border-line bg-sheet px-2 py-1.5 disabled:opacity-60";
const FIXED = "fixed";
const NEED: Record<ImportField["need"], string> = { required: "obrigatório", one_of: "um dos dois", recommended: "recomendado", optional: "" };
const MATCH: Partial<Record<ImportField["match"], string>> = { similar: "sugerida pelo nome", content: "sugerida pelo conteúdo" };

/** De-para do lote: de qual coluna da planilha vem cada campo, com a conferência dos valores ao lado. */
export function ImportMapping({ found, checking, disabled, change }: Props) {
  const [showAll, setShowAll] = useState(false);
  // valor fixo escolhido mas ainda sem texto: só existe na tela, o servidor não guarda valor vazio
  const [fixing, setFixing] = useState<Set<string>>(new Set());

  const columns = Object.fromEntries(found.fields.filter((f) => f.column !== null).map((f) => [f.name, f.column as number]));
  const fixed = Object.fromEntries(found.fields.filter((f) => f.fixed).map((f) => [f.name, f.fixed as string]));

  const pick = (name: string, value: string) => {
    const cols = { ...columns };
    const fix = { ...fixed };
    delete cols[name];
    delete fix[name];
    const waiting = new Set(fixing);
    if (value === FIXED) waiting.add(name);
    else waiting.delete(name);
    if (value !== FIXED && value !== "") cols[name] = Number(value);
    setFixing(waiting);
    change({ columns: cols, fixed: fix });
  };
  const setFixed = (name: string, value: string) => {
    if ((fixed[name] ?? "") !== value.trim()) change({ columns, fixed: { ...fixed, [name]: value } });
  };

  const main = found.fields.filter((f) => f.need !== "optional" || f.column !== null || f.fixed || fixing.has(f.name));
  const order: ImportField["need"][] = ["required", "one_of", "recommended", "optional"];
  main.sort((a, b) => order.indexOf(a.need) - order.indexOf(b.need));
  const rest = found.fields.filter((f) => !main.includes(f));

  const row = (f: ImportField) => {
    const isFixed = !!f.fixed || fixing.has(f.name);
    const col = found.columns.find((c) => c.index === f.column);
    const shared = found.fields.filter((o) => o.name !== f.name && o.column !== null && o.column === f.column).map((o) => o.label);
    return (
      <tr key={f.name} className="border-t border-line/70 align-top">
        <td className="px-3 py-2">
          <span className="flex items-center gap-1 font-medium">{f.label} <InfoTip text={f.help} label={`Ajuda: ${f.label}`} size={13} /></span>
          {NEED[f.need] && <span className={`text-[12px] ${f.need === "required" || f.need === "one_of" ? "text-ink/70" : "text-muted"}`}>{NEED[f.need]}</span>}
        </td>
        <td className="px-3 py-2">
          <select value={isFixed ? FIXED : f.column ?? ""} onChange={(e) => pick(f.name, e.target.value)} disabled={disabled}
            aria-label={`Coluna da planilha para ${f.label}`} className={control}>
            <option value="">Não usar</option>
            {f.can_fix && <option value={FIXED}>Mesmo valor para todos…</option>}
            <optgroup label="Colunas da planilha">
              {found.columns.map((c) => <option key={c.index} value={c.index}>{c.name}</option>)}
            </optgroup>
          </select>
          {isFixed && (f.choices.length ? (
            <select value={f.fixed ?? ""} onChange={(e) => setFixed(f.name, e.target.value)} disabled={disabled} aria-label={`Valor de ${f.label} para todos`} className={`${control} mt-1.5`}>
              <option value="">Escolha o valor…</option>
              {f.choices.map((c) => <option key={c}>{c}</option>)}
            </select>
          ) : (
            <input defaultValue={f.fixed ?? ""} onBlur={(e) => setFixed(f.name, e.target.value)} onKeyDown={(e) => e.key === "Enter" && setFixed(f.name, e.currentTarget.value)}
              disabled={disabled} aria-label={`Valor de ${f.label} para todos`} placeholder="Valor para todos os chamados" className={`${control} mt-1.5`} />
          ))}
          {MATCH[f.match] && <span className="mt-0.5 block text-[12px] text-warn">{MATCH[f.match]}: confira</span>}
          {shared.length > 0 && <span className="mt-0.5 block text-[12px] text-muted">mesma coluna de {shared.join(", ")}</span>}
        </td>
        <td className="max-w-[220px] px-3 py-2 text-[12px] text-muted">
          {col?.samples.map((s, i) => <div key={i} className="truncate" title={s}>{s}</div>)}
        </td>
        <td className="px-3 py-2 text-[12px]"><Check f={f} rows={found.rows} missing={!col && !f.fixed} group={found.fields} /></td>
      </tr>
    );
  };

  return (
    <div className="grid gap-4 text-sm">
      <div className="flex flex-wrap items-end gap-x-5 gap-y-2">
        <div className="mr-auto">
          <p className="font-medium">{found.rows} chamado(s) na planilha</p>
          <p className="text-muted">Confira de qual coluna da sua planilha vem cada campo. As datas, listas e números são conferidos na hora.</p>
        </div>
        {checking && <span className="flex items-center gap-1.5 text-muted" role="status"><Loader2 size={14} className="animate-spin" /> conferindo…</span>}
        {found.sheets.length > 1 && (
          <label className="w-44 text-muted">Aba
            <select value={found.sheet} onChange={(e) => { setFixing(new Set()); change({ sheet: e.target.value }); }} disabled={disabled} className={`${control} text-ink`}>
              {found.sheets.map((s) => <option key={s}>{s}</option>)}
            </select>
          </label>
        )}
        <label className="w-36 text-muted">Linha do cabeçalho
          <input key={`${found.sheet}-${found.header_row}`} type="number" min={1} defaultValue={found.header_row} disabled={disabled} className={`${control} text-ink`}
            onBlur={(e) => {
              const n = Number(e.target.value);
              if (n >= 1 && n !== found.header_row) { setFixing(new Set()); change({ sheet: found.sheet, header_row: n }); }
            }} />
        </label>
      </div>

      {found.missing.length > 0 && (
        <p role="status" className="flex items-start gap-2 rounded-lg border border-bad/40 px-3 py-2 text-bad">
          <CircleX size={16} className="mt-0.5 shrink-0" /> <span>Falta escolher a coluna de: <b>{found.missing.join("; ")}</b>.</span>
        </p>
      )}

      <div className="max-h-[50vh] overflow-auto rounded-lg border border-line">
        <table className="w-full min-w-[820px] text-[13px]">
          <thead className="sticky top-0 z-10 bg-paper text-left text-muted">
            <tr>
              <th className="w-[23%] px-3 py-2 font-medium">Campo do Atest.AI</th>
              <th className="w-[28%] px-3 py-2 font-medium">Coluna da sua planilha</th>
              <th className="px-3 py-2 font-medium">Exemplos</th>
              <th className="w-[27%] px-3 py-2 font-medium">Conferência</th>
            </tr>
          </thead>
          <tbody>
            {main.map(row)}
            {rest.length > 0 && (
              <tr className="border-t border-line/70">
                <td colSpan={4} className="px-3 py-2">
                  <button type="button" onClick={() => setShowAll(!showAll)} aria-expanded={showAll} className="flex items-center gap-1 text-blueprint hover:underline">
                    {showAll ? <ChevronDown size={14} /> : <ChevronRight size={14} />} {rest.length} campo(s) opcional(is) sem coluna
                  </button>
                </td>
              </tr>
            )}
            {showAll && rest.map(row)}
          </tbody>
        </table>
      </div>
      {found.unknown_columns.length > 0 && (
        <p className="text-[12px] text-muted">Colunas da planilha que não serão usadas: {found.unknown_columns.join(", ")}</p>
      )}
    </div>
  );
}

function Check({ f, rows, missing, group }: { f: ImportField; rows: number; missing: boolean; group: ImportField[] }) {
  if (missing) {
    if (f.need === "required") return <span className="flex items-center gap-1 text-bad"><CircleX size={14} /> falta escolher</span>;
    if (f.need === "one_of" && f.name === "pasta_anexos") return <span className="text-muted">Se as pastas têm o número do chamado, escolha a coluna dele.</span>;
    if (f.name === "data_abertura") return <span className="flex items-center gap-1 text-warn"><AlertTriangle size={14} /> sem ela, o backtest perde a ordem</span>;
    return <span className="text-muted">—</span>;
  }
  const blank = rows - f.filled;
  // num par "um dos dois", o branco só importa se o outro campo também não vier
  const pairs = [["agencia_nome", "agencia_codigo"], ["planilha_orcamento", "pasta_anexos"]];
  const other = pairs.find((p) => p.includes(f.name))?.find((n) => n !== f.name);
  const covered = !!other && group.some((o) => o.name === other && (o.column !== null || o.fixed));
  const badBlank = blank > 0 && (f.need === "required" || (f.need === "one_of" && !covered));
  const tone = f.blocking ? "text-bad" : "text-warn";
  return (
    <div className="space-y-0.5">
      {!f.invalid && !badBlank && <span className="flex items-center gap-1 text-ok"><CircleCheck size={14} /> {f.filled} de {rows} preenchido(s)</span>}
      {badBlank && <span className="flex items-center gap-1 text-bad"><CircleX size={14} /> {blank} em branco</span>}
      {f.invalid > 0 && <span className={`flex items-center gap-1 ${tone}`}>{f.blocking ? <CircleX size={14} /> : <AlertTriangle size={14} />} {f.invalid} valor(es) inválido(s)</span>}
      {f.examples.map((e) => (
        <div key={e.line} className="text-muted">linha {e.line}: <b className="font-medium text-ink">{e.value}</b> <ArrowRight size={11} className="inline" /> {e.reason}</div>
      ))}
    </div>
  );
}
