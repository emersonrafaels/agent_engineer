import { Plus, RotateCcw, Trash2 } from "lucide-react";
import { useState } from "react";
import type { BdiConfig, BdiKey } from "../../api";
import { InfoBox } from "../ui/InfoBox";
import { InfoTip, Tooltip } from "../ui/Tooltip";
import { NumberField, numText, same } from "./SettingRow";

const COLUMNS: { key: BdiKey; label: string; tip: string }[] = [
  { key: "SETA", label: "SETA", tip: "Vale para os chamados da esteira SETA." },
  { key: "SISR", label: "SISR", tip: "Vale para os chamados da esteira SISR." },
  { key: "*", label: "As duas", tip: "Usado quando a esteira do chamado está em branco nesta linha." },
];
const plain = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim().replace(/\s+/g, " ").toLowerCase();
const isEmpty = (row?: BdiConfig[string]) => !row || COLUMNS.every((c) => row[c.key] == null);

/** Configuração › BDI por região: o fator que multiplica o preço LPU. O padrão vem de data/references/bdi/bdi.xlsx. */
export function BdiEditor({ data, base, agencies, onChange }: {
  data: BdiConfig; base: BdiConfig; agencies: Record<string, number>; onChange: (d: BdiConfig) => void;
}) {
  const [name, setName] = useState("");
  const [opened, setOpened] = useState<string[]>([]); // regiões incluídas agora, ainda sem valor
  const set = (region: string, key: BdiKey, v: number | null) => onChange({ ...data, [region]: { ...data[region], [key]: v } });
  const nAgencies = (region: string) => Object.entries(agencies).filter(([k]) => plain(k) === plain(region)).reduce((s, [, n]) => s + n, 0);

  const all = [...new Set([...Object.keys(base), ...Object.keys(data), ...opened])];
  const visible = all.filter((r) => !isEmpty(data[r]) || opened.includes(r));
  const removed = all.filter((r) => isEmpty(data[r]) && !isEmpty(base[r]) && !opened.includes(r));
  // região da base de agências em que falta o BDI de alguma esteira: o preço é comparado com a LPU pura
  const missing = Object.keys(agencies).flatMap((r) => {
    const row = Object.entries(data).find(([k]) => plain(k) === plain(r))?.[1];
    const ws = (["SETA", "SISR"] as const).filter((w) => row?.[w] == null && row?.["*"] == null);
    return ws.length ? [`${r} (${ws.join(" e ")})`] : [];
  });

  const remove = (region: string) => {
    setOpened(opened.filter((r) => r !== region));
    if (base[region]) onChange({ ...data, [region]: Object.fromEntries(Object.keys(base[region]).map((k) => [k, null])) });
    else onChange(Object.fromEntries(Object.entries(data).filter(([k]) => k !== region)));
  };
  const restore = (region: string) => onChange({ ...data, [region]: { ...base[region] } });
  const duplicate = visible.some((r) => plain(r) === plain(name));
  const add = () => {
    const n = name.trim().replace(/\s+/g, " ");
    if (!n || duplicate) return;
    setOpened([...opened, all.find((r) => plain(r) === plain(n)) ?? n]);
    setName("");
  };

  return (
    <div className="space-y-5">
      <InfoBox id="admin-bdi" title="Como o BDI entra na conta">
        O item da LPU passa se o preço for até <b>preço LPU × BDI</b> da região da agência. Ex.: item de R$ 10,00 com BDI 1,25 vale até R$ 12,50.
        BDI 1 usa o preço LPU puro. Os valores de fábrica vêm de <span className="font-mono">data/references/bdi/bdi.xlsx</span>; o que você muda aqui vale por cima da planilha.
      </InfoBox>
      {missing.length > 0 && (
        <InfoBox tone="warn" title="Há agências em região sem BDI">
          {missing.join(", ")}: os preços dessas agências são comparados com a LPU sem BDI.
        </InfoBox>
      )}

      <section className="rounded-xl border border-line bg-sheet">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-sm">
            <thead className="bg-paper/60 text-left text-[12px] text-muted">
              <tr>
                <th className="px-5 py-2 font-medium">Região</th>
                {COLUMNS.map((c) => <th key={c.key} className="px-3 py-2 text-right font-medium"><span className="inline-flex items-center gap-1">{c.label} <InfoTip text={c.tip} size={12} /></span></th>)}
                <th className="px-3 py-2 text-right font-medium">Agências</th>
                <th className="w-24 px-4 py-2"><span className="sr-only">Ações</span></th>
              </tr>
            </thead>
            <tbody>
              {visible.map((r) => {
                const changed = COLUMNS.some((c) => (data[r]?.[c.key] ?? null) !== (base[r]?.[c.key] ?? null));
                return (
                  <tr key={r} className="border-t border-line/70">
                    <th scope="row" className="px-5 py-2 text-left font-medium">{r}{!base[r] && <span className="ml-2 rounded bg-blueprint-soft px-1.5 text-[11px] font-semibold text-blueprint">incluída no portal</span>}</th>
                    {COLUMNS.map((c) => {
                      const v = data[r]?.[c.key] ?? null;
                      const b = base[r]?.[c.key] ?? null;
                      return (
                        <td key={c.key} className="px-3 py-1.5">
                          <div className="flex flex-col items-end">
                            <NumberField value={v} onChange={(n) => set(r, c.key, n)} label={`BDI ${r}, ${c.label}`} min={1} max={5} allowEmpty placeholder="—" changed={v !== b} width="w-20" />
                            {v !== b && base[r] && <span className="text-[11px] text-muted">planilha: {b === null ? "—" : numText(b)}</span>}
                          </div>
                        </td>
                      );
                    })}
                    <td className="px-3 py-2 text-right tabular-nums text-muted">{nAgencies(r)}</td>
                    <td className="px-4 py-2 text-right">
                      <span className="inline-flex gap-1">
                        {changed && base[r] && <Tooltip content="Voltar aos valores da planilha"><button onClick={() => restore(r)} aria-label={`Voltar ${r} à planilha`} className="rounded-md p-1 text-warn hover:bg-paper"><RotateCcw size={15} /></button></Tooltip>}
                        <Tooltip content="Tirar a região da tabela"><button onClick={() => remove(r)} aria-label={`Tirar ${r}`} className="rounded-md p-1 text-muted hover:bg-[#fbefed] hover:text-bad"><Trash2 size={15} /></button></Tooltip>
                      </span>
                    </td>
                  </tr>
                );
              })}
              {!visible.length && <tr><td colSpan={6} className="p-6 text-center text-muted">Nenhuma região: todos os preços são comparados com a LPU sem BDI.</td></tr>}
            </tbody>
          </table>
        </div>
        <form onSubmit={(e) => { e.preventDefault(); add(); }} className="flex flex-wrap items-center gap-2 border-t border-line px-5 py-3">
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} placeholder="Nova região" aria-label="Nova região" list="regioes-da-base"
            className="w-56 rounded-md border border-line px-2.5 py-1.5 text-sm outline-none focus:border-blueprint" />
          <datalist id="regioes-da-base">{Object.keys(agencies).filter((a) => !visible.some((r) => plain(r) === plain(a))).map((a) => <option key={a} value={a} />)}</datalist>
          <button disabled={!name.trim() || duplicate} className="flex items-center gap-1.5 rounded-md px-2 py-1 text-sm font-medium text-blueprint hover:bg-blueprint-soft disabled:opacity-50"><Plus size={14} /> Incluir região</button>
          {duplicate && name.trim() && <span className="text-[12px] text-bad">Essa região já está na tabela.</span>}
          {!duplicate && <span className="text-[12px] text-muted">Use o nome como está na base de agências.</span>}
        </form>
      </section>

      {removed.length > 0 && (
        <p className="text-[13px] text-muted">
          Tiradas pelo portal: {removed.map((r, i) => <span key={r}>{i > 0 && ", "}<button onClick={() => restore(r)} className="font-medium text-blueprint hover:underline">{r} (trazer de volta)</button></span>)}
        </p>
      )}
      {same(data, base) && <p className="text-[13px] text-muted">Para trocar a base de agências ou a LPU, atualize as planilhas em <span className="font-mono">data/references</span>.</p>}
    </div>
  );
}
