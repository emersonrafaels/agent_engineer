import { Plus, RotateCcw, Search, Trash2 } from "lucide-react";
import { useState } from "react";
import type { CostsConfig, ModelPrice } from "../../api";
import { InfoBox } from "../ui/InfoBox";
import { Tooltip } from "../ui/Tooltip";
import { Card, NumberField, numText, Row, same } from "./SettingRow";

const FIELDS: [keyof ModelPrice, string][] = [["input", "Entrada"], ["output", "Saída"], ["cache_write", "Gravação de cache"], ["cache_read", "Leitura de cache"]];

/** Configuração › Custos: cotação, desconto do lote e preço por modelo ([costs]). */
export function CostsEditor({ data, base, inUse, onChange }: { data: CostsConfig; base: CostsConfig; inUse: string[]; onChange: (d: CostsConfig) => void }) {
  const c = data.costs;
  const b = base.costs;
  const [q, setQ] = useState("");
  const [name, setName] = useState("");
  const set = (patch: Partial<CostsConfig["costs"]>) => onChange({ costs: { ...c, ...patch } });
  const setPrice = (model: string, patch: Partial<ModelPrice>) => set({ prices: { ...c.prices, [model]: { ...c.prices[model], ...patch } } });
  const priced = (m: string) => !!(c.prices[m] ?? c.prices[m.split(":").slice(1).join(":")]);
  const noPrice = [...new Set(inUse)].filter((m) => m && !priced(m));
  const models = Object.keys(c.prices).filter((m) => m.toLowerCase().includes(q.trim().toLowerCase()));
  const id = name.trim();
  const bad = /\s/.test(id) ? "O nome do modelo não tem espaços." : c.prices[id] ? "Esse modelo já está na tabela." : "";
  const add = (m: string) => { set({ prices: { [m]: { input: 0, output: 0, cache_write: 0, cache_read: 0 }, ...c.prices } }); setName(""); setQ(""); };

  return (
    <div className="space-y-5">
      <InfoBox id="admin-costs">
        Usado só para <b>estimar o custo</b> mostrado nas execuções e na Operação. Vale para as próximas análises; os custos já gravados não são recalculados.
      </InfoBox>
      {noPrice.length > 0 && (
        <InfoBox tone="warn" title="Modelo em uso sem preço">
          {noPrice.map((m) => <span key={m} className="mr-3 inline-flex items-center gap-2"><span className="font-mono text-[13px]">{m}</span><button onClick={() => add(m)} className="font-medium text-blueprint hover:underline">Incluir preço</button></span>)}
          <span className="block">Sem preço, o custo dele é registrado como zero.</span>
        </InfoBox>
      )}
      <Card title="Conversão">
        <Row label="Cotação do dólar" hint="Converte o custo do modelo, que é cobrado em dólar." changed={c.usd_brl_rate !== b.usd_brl_rate} fileValue={`R$ ${numText(b.usd_brl_rate)}`}>
          <NumberField value={c.usd_brl_rate} onChange={(v) => v !== null && set({ usd_brl_rate: v })} label="Cotação do dólar" unit="R$" min={0.01} max={1000} changed={c.usd_brl_rate !== b.usd_brl_rate} />
        </Row>
        <Row label="Desconto do envio em lote" hint="Quanto o lote custa a menos que o envio síncrono." changed={c.batch_discount !== b.batch_discount} fileValue={`${numText(Math.round(b.batch_discount * 1000) / 10)}%`}>
          <NumberField value={Math.round(c.batch_discount * 1000) / 10} onChange={(v) => v !== null && set({ batch_discount: Math.round(v * 10) / 1000 })} label="Desconto do envio em lote" unit="%" min={0} max={100} changed={c.batch_discount !== b.batch_discount} />
        </Row>
      </Card>

      <section className="rounded-xl border border-line bg-sheet">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-3">
          <div>
            <h3 className="font-semibold">Preço por modelo</h3>
            <p className="text-[13px] text-muted">Em dólar, por milhão de tokens. Use 0 onde não há cobrança.</p>
          </div>
          <label className="flex items-center gap-1.5 rounded-md border border-line px-2 py-1.5 text-sm"><Search size={14} className="text-muted" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Buscar modelo" aria-label="Buscar modelo" className="w-44 bg-transparent outline-none" /></label>
        </header>
        <form onSubmit={(e) => { e.preventDefault(); if (id && !bad) add(id); }} className="flex flex-wrap items-center gap-2 border-b border-line px-5 py-2.5">
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Novo modelo, ex.: openai:gpt-4.1" aria-label="Novo modelo" spellCheck={false}
            className="w-72 rounded-md border border-line px-2.5 py-1.5 text-sm outline-none focus:border-blueprint" />
          <button disabled={!id || !!bad} className="flex items-center gap-1.5 rounded-md px-2 py-1 text-sm font-medium text-blueprint hover:bg-blueprint-soft disabled:opacity-50"><Plus size={14} /> Incluir modelo</button>
          {bad && id && <span className="text-[12px] text-bad">{bad}</span>}
        </form>
        <div className="max-h-[560px] overflow-auto">
          <table className="w-full min-w-[680px] text-sm">
            <thead className="sticky top-0 z-10 bg-paper text-left text-[12px] text-muted">
              <tr><th className="px-5 py-2 font-medium">Modelo</th>{FIELDS.map(([k, l]) => <th key={k} className="px-2 py-2 text-right font-medium">{l}</th>)}<th className="w-14 px-3 py-2"><span className="sr-only">Ações</span></th></tr>
            </thead>
            <tbody>
              {models.map((m) => {
                const fromFile = b.prices[m];
                return (
                  <tr key={m} className="border-t border-line/70">
                    <th scope="row" className="px-5 py-1.5 text-left font-mono text-[12px] font-medium">{m}{!fromFile && <span className="ml-2 rounded bg-blueprint-soft px-1.5 font-sans text-[11px] font-semibold text-blueprint">incluído no portal</span>}</th>
                    {FIELDS.map(([k, l]) => <td key={k} className="px-2 py-1"><div className="flex justify-end"><NumberField value={c.prices[m][k]} onChange={(v) => v !== null && setPrice(m, { [k]: v })} label={`${m}, ${l.toLowerCase()}`} min={0} max={10000} width="w-20" changed={!!fromFile && fromFile[k] !== c.prices[m][k]} /></div></td>)}
                    <td className="px-3 py-1 text-right">
                      {!fromFile
                        ? <Tooltip content="Tirar o modelo da tabela"><button onClick={() => set({ prices: Object.fromEntries(Object.entries(c.prices).filter(([k]) => k !== m)) })} aria-label={`Tirar ${m}`} className="rounded-md p-1 text-muted hover:bg-[#fbefed] hover:text-bad"><Trash2 size={15} /></button></Tooltip>
                        : !same(fromFile, c.prices[m]) && <Tooltip content="Voltar ao preço do arquivo"><button onClick={() => setPrice(m, fromFile)} aria-label={`Voltar ${m} ao preço do arquivo`} className="rounded-md p-1 text-warn hover:bg-paper"><RotateCcw size={15} /></button></Tooltip>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {!models.length && <p className="p-6 text-center text-sm text-muted">Nenhum modelo com esse nome.</p>}
        </div>
      </section>
    </div>
  );
}
