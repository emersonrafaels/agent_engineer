import { useEffect, useState } from "react";
import { api, type Dataset, type ExecutionConfig } from "../../api";
import { InfoBox } from "../ui/InfoBox";
import { Switch } from "../ui/Switch";
import { Card, NumberField, numText, Row, same, selectClass } from "./SettingRow";

type Num = { key: string; label: string; hint: string; unit: string; min: number; max: number; integer?: boolean };
const TIMES: Num[] = [
  { key: "timeout_base_s", label: "Base", hint: "Parte fixa de toda chamada.", unit: "s", min: 0, max: 3600 },
  { key: "timeout_per_image_s", label: "Por imagem", hint: "Somado para cada foto enviada.", unit: "s", min: 0, max: 600 },
  { key: "timeout_per_document_s", label: "Por PDF", hint: "Somado para cada PDF enviado.", unit: "s", min: 0, max: 600 },
  { key: "timeout_per_1k_tokens_s", label: "Por mil tokens de resposta", hint: "Respostas longas ganham mais tempo.", unit: "s", min: 0, max: 600 },
  { key: "timeout_min_s", label: "Mínimo", hint: "Nenhuma chamada espera menos que isso.", unit: "s", min: 1, max: 3600 },
  { key: "timeout_max_s", label: "Máximo", hint: "Nenhuma chamada espera mais que isso.", unit: "s", min: 1, max: 3600 },
];
const BATCH: Num[] = [
  { key: "batch_collect_window_s", label: "Espera para juntar chamadas", hint: "Quanto o lote espera antes de sair, para levar chamadas de mais chamados.", unit: "s", min: 0, max: 600 },
  { key: "batch_poll_interval_s", label: "Intervalo de consulta", hint: "De quanto em quanto tempo o sistema pergunta se o lote terminou.", unit: "s", min: 1, max: 3600 },
  { key: "batch_max_hours", label: "Prazo máximo", hint: "Depois disso o lote é dado como perdido.", unit: "h", min: 1, max: 72 },
];
const EFFORT: [string, string][] = [["", "Padrão do modelo"], ["low", "Baixo"], ["medium", "Médio"], ["high", "Alto"], ["xhigh", "Muito alto"], ["max", "Máximo"]];
const PHASE: Record<number, string> = { 1: "Fase 1 (MVP)", 2: "Fase 2 (completa)" };
const KIND: Record<string, string> = { sync: "Síncrono", batch: "Em lote" };

/** Configuração › Limites de execução: [pipeline], [llm], [batch] e a cota da IARA. */
export function ExecutionEditor({ data, base, onChange }: { data: ExecutionConfig; base: ExecutionConfig; onChange: (d: ExecutionConfig) => void }) {
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  useEffect(() => { api.datasets().then((d) => setDatasets(d.filter((x) => x.name !== "all"))).catch(() => undefined); }, []);
  type Group = "pipeline" | "llm" | "batch";
  const set = (group: Group, patch: object) => onChange({ ...data, [group]: { ...data[group], ...patch } });
  const number = (group: Group, n: Num) => {
    const v = (data[group] as unknown as Record<string, number>)[n.key];
    const b = (base[group] as unknown as Record<string, number>)[n.key];
    return (
      <Row key={n.key} label={n.label} hint={n.hint} changed={v !== b} fileValue={`${numText(b)} ${n.unit}`}>
        <NumberField value={v} onChange={(x) => x !== null && set(group, { [n.key]: x })} label={n.label} unit={n.unit} min={n.min} max={n.max} integer={n.integer} changed={v !== b} />
      </Row>
    );
  };
  const iara = data.llm.provider_options?.iara;
  const iaraBase = base.llm.provider_options?.iara;
  const setIara = (patch: object) => set("llm", { provider_options: { iara: { ...iara, ...patch } } });
  const skip = data.pipeline.related_skip_datasets;
  const names = [...new Set([...datasets.map((d) => d.name), ...base.pipeline.related_skip_datasets, ...skip])];
  const t = data.llm;
  const limit = (images: number, tokens: number) =>
    Math.min(t.timeout_max_s, Math.max(t.timeout_min_s, t.timeout_base_s + images * t.timeout_per_image_s + tokens * t.timeout_per_1k_tokens_s));

  return (
    <div className="space-y-5">
      <InfoBox id="admin-execution" title="Vale para as próximas execuções">
        Quem já está rodando termina com a configuração antiga. Uma execução interrompida pede confirmação para continuar se a fase, o esforço, o tamanho da imagem ou a lista de conjuntos mudou.
      </InfoBox>

      <Card title="Análise">
        <Row label="Fase padrão" hint="A Fase 2 inclui foto do antes, fotos ilegíveis ou reaproveitadas e data das fotos e dos documentos." changed={data.pipeline.phase !== base.pipeline.phase} fileValue={PHASE[base.pipeline.phase]}>
          <select value={data.pipeline.phase} onChange={(e) => set("pipeline", { phase: Number(e.target.value) })} className={selectClass(data.pipeline.phase !== base.pipeline.phase)} aria-label="Fase padrão">
            {[1, 2].map((p) => <option key={p} value={p}>{PHASE[p]}</option>)}
          </select>
        </Row>
        {number("pipeline", { key: "parallel", label: "Chamados em paralelo", hint: "No envio síncrono. Diminua se o provedor recusar por limite de uso.", unit: "", min: 1, max: 32, integer: true })}
        <Row label="Esforço de raciocínio" hint="Mais esforço costuma melhorar a análise e custa mais tokens. OpenAI e IARA aceitam de baixo a alto; nos demais valores, usam o padrão." changed={data.llm.effort !== base.llm.effort} fileValue={EFFORT.find(([k]) => k === base.llm.effort)?.[1]}>
          <select value={data.llm.effort} onChange={(e) => set("llm", { effort: e.target.value })} className={selectClass(data.llm.effort !== base.llm.effort)} aria-label="Esforço de raciocínio">
            {EFFORT.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </Row>
        <Row label="Reaproveitar respostas salvas" hint="Repetir a mesma análise não chama o modelo de novo nem gera custo." changed={data.llm.use_disk_cache !== base.llm.use_disk_cache} fileValue={base.llm.use_disk_cache ? "sim" : "não"}>
          <Switch on={data.llm.use_disk_cache} onChange={(v) => set("llm", { use_disk_cache: v })} label="Reaproveitar respostas salvas" />
        </Row>
        <div className="px-5 py-3">
          <p className="text-sm font-medium">Conjuntos fora da comparação entre chamados da mesma agência</p>
          <p className="mb-2 text-[13px] text-muted">Marque os conjuntos de exemplo em que a agência foi sorteada: eles gerariam duplicados falsos.</p>
          <div className="flex flex-wrap gap-x-5 gap-y-1.5 text-sm">
            {names.map((n) => (
              <label key={n} className="flex items-center gap-2">
                <input type="checkbox" checked={skip.includes(n)}
                  onChange={(e) => { const next = e.target.checked ? [...skip, n] : skip.filter((x) => x !== n); set("pipeline", { related_skip_datasets: same([...next].sort(), [...base.pipeline.related_skip_datasets].sort()) ? base.pipeline.related_skip_datasets : next }); }} />
                {datasets.find((d) => d.name === n)?.label.split(" (")[0] ?? n}
              </label>
            ))}
          </div>
        </div>
      </Card>

      <Card title="Imagens">
        {number("llm", { key: "max_images_per_call", label: "Imagens por chamada", hint: "Chamados com mais fotos são analisados em partes.", unit: "", min: 1, max: 100, integer: true })}
        {number("llm", { key: "image_max_side", label: "Tamanho máximo da imagem", hint: "Lado maior da foto enviada ao modelo. Maior mostra mais detalhe e custa mais.", unit: "px", min: 256, max: 8000, integer: true })}
      </Card>

      <Card title="Tempo limite por chamada" sub={<>Calculado pelo tamanho do pedido. Com estes valores: {Math.round(limit(0, 4))} s sem imagens e {Math.round(limit(20, 4))} s com 20 fotos (resposta de até 4 mil tokens).</>}>
        {TIMES.map((n) => number("llm", n))}
        {number("llm", { key: "max_retries", label: "Novas tentativas", hint: "Quantas vezes repetir uma chamada que falhou por motivo passageiro.", unit: "", min: 0, max: 20, integer: true })}
        {t.timeout_min_s > t.timeout_max_s && <p role="alert" className="px-5 py-2 text-[13px] text-bad">O mínimo precisa ser menor ou igual ao máximo.</p>}
      </Card>

      <Card title="Envio" sub="Em lote sai mais barato, mas o resultado pode levar horas.">
        <Row label="Envio padrão" hint="A pessoa pode trocar na barra de execução, se ela estiver visível." changed={data.batch.kind !== base.batch.kind} fileValue={KIND[base.batch.kind]}>
          <select value={data.batch.kind} onChange={(e) => set("batch", { kind: e.target.value })} className={selectClass(data.batch.kind !== base.batch.kind)} aria-label="Envio padrão">
            {Object.entries(KIND).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </Row>
        {BATCH.map((n) => number("batch", n))}
      </Card>

      {iara && iaraBase && (
        <Card title="Cota da IARA" sub="Só vale quando o modelo é da IARA.">
          <Row label="Chamadas ao mesmo tempo" hint="Por modelo. 0 = sem limite; se o limite de uso se repetir, use 2." changed={iara.max_concurrent !== iaraBase.max_concurrent} fileValue={numText(iaraBase.max_concurrent)}>
            <NumberField value={iara.max_concurrent} onChange={(v) => v !== null && setIara({ max_concurrent: v })} label="Chamadas ao mesmo tempo" unit="" min={0} max={100} integer changed={iara.max_concurrent !== iaraBase.max_concurrent} />
          </Row>
          <Row label="Espera pela cota" hint="Quanto cada chamada espera a cota voltar antes de desistir." changed={iara.rate_limit_max_wait_s !== iaraBase.rate_limit_max_wait_s} fileValue={`${numText(iaraBase.rate_limit_max_wait_s)} s`}>
            <NumberField value={iara.rate_limit_max_wait_s} onChange={(v) => v !== null && setIara({ rate_limit_max_wait_s: v })} label="Espera pela cota" unit="s" min={0} max={3600} changed={iara.rate_limit_max_wait_s !== iaraBase.rate_limit_max_wait_s} />
          </Row>
        </Card>
      )}
    </div>
  );
}
