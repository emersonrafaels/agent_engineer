import { AlertTriangle, RotateCcw } from "lucide-react";
import type { AdminModelsInfo, ModelOption, ModelsConfig } from "../../api";
import { providerLabel, TASK_LABELS } from "../../format";
import { InfoBox } from "../ui/InfoBox";
import { ModelCombobox } from "../ui/ModelCombobox";
import { Switch } from "../ui/Switch";
import { Tooltip } from "../ui/Tooltip";
import { Card, ChangedBadge, Row, same, selectClass } from "./SettingRow";

const ROLES = [["main", "Principal"], ["fast", "Rápido"]] as const;
const ROLE_HINT = {
  main: "Escopo, orçamento, fotos, documentos e chamados da agência.",
  fast: "Identificação dos anexos e redação do parecer.",
};
const JSON_MODES: Record<string, string> = { json_schema: "Esquema (recomendado)", json_object: "JSON livre", prompt: "Só pelo prompt" };
const PDF_MODES: Record<string, string> = { file: "Enviar o arquivo", text: "Extrair o texto" };
const providerOf = (m: string) => (m.includes(":") ? m.split(":")[0] : "anthropic");

/** Configuração › Modelos e provedores: [models], [panel.providers] e o formato de envio da IARA. */
export function ModelsEditor({ data, base, info, onChange }: { data: ModelsConfig; base: ModelsConfig; info: AdminModelsInfo; onChange: (d: ModelsConfig) => void }) {
  const setModels = (patch: Partial<ModelsConfig["models"]>) => onChange({ ...data, models: { ...data.models, ...patch } });
  const providers = data.panel.providers;
  const setProvider = (id: string, patch: Partial<ModelsConfig["panel"]["providers"][string]>) =>
    onChange({ ...data, panel: { ...data.panel, providers: { ...providers, [id]: { ...providers[id], ...patch } } } });
  const iara = data.llm?.provider_options.iara;
  const iaraBase = base.llm?.provider_options.iara;
  const setIara = (patch: Partial<NonNullable<typeof iara>>) => onChange({ ...data, llm: { provider_options: { iara: { ...iara!, ...patch } } } });

  const needsKey = (m: string) => !!m && !info.keyed_providers.includes(providerOf(m));
  const withVision = info.options.filter((o) => !o.text_only);
  const combo = (label: string, value: string, fromFile: string, options: ModelOption[], change: (v: string) => void) => (
    <ModelCombobox label={label} value={value} onChange={change} options={options} defaultId={fromFile} availableProviders={info.keyed_providers} />
  );
  /** Modelo opcional (tarefa, contingência): vazio segue o papel. */
  const optional = (label: string, kind: "tasks" | "fallback", key: string, options: ModelOption[], empty: string) => {
    const value = data.models[kind][key] ?? "";
    return (
      <span className="flex items-center gap-2">
        {value
          ? <>{combo(label, value, base.models[kind][key] ?? "", options, (v) => setModels({ [kind]: { ...data.models[kind], [key]: v } }))}
              <Tooltip content={empty}><button onClick={() => setModels({ [kind]: { ...data.models[kind], [key]: "" } })} aria-label={`${label}: ${empty}`} className="rounded-md p-1 text-muted hover:bg-paper hover:text-ink"><RotateCcw size={15} /></button></Tooltip></>
          : <><span className="text-[13px] text-muted">{empty}</span>{combo(label, "", "", options, (v) => setModels({ [kind]: { ...data.models[kind], [key]: v } }))}</>}
      </span>
    );
  };
  const changedIn = (kind: "tasks" | "fallback", key: string) => (data.models[kind][key] ?? "") !== (base.models[kind][key] ?? "");
  const noKey = [...new Set([data.models.main, data.models.fast].filter(needsKey).map(providerOf))];

  return (
    <div className="space-y-5">
      <InfoBox id="admin-models" title="Trocar de modelo muda os pareceres">
        Depois de trocar, rode a <b>Validação</b> no modo API para medir o impacto: o modo simulado responde pelo gabarito e não mostra diferença entre modelos.
        As chaves de acesso não aparecem aqui: ficam em <span className="font-mono">config/.secrets.toml</span> ou nas variáveis de ambiente.
      </InfoBox>
      {noKey.length > 0 && (
        <InfoBox tone="warn" title="Provedor sem credencial">
          {noKey.map((p) => `${providerLabel(p)} (${(info.credentials[p] ?? []).join(", ") || "sem variável definida"})`).join("; ")}: análises no modo API vão falhar até a chave ser configurada no servidor.
        </InfoBox>
      )}

      <Card title="Modelos padrão" sub="Usados quando a pessoa não escolhe outro na barra de execução.">
        {ROLES.map(([role, label]) => (
          <Row key={role} label={label} hint={ROLE_HINT[role]} changed={data.models[role] !== base.models[role]} fileValue={base.models[role]}>
            {combo(label, data.models[role], base.models[role], withVision, (v) => setModels({ [role]: v }))}
          </Row>
        ))}
      </Card>

      <Card title="Contingência" sub="Entra só se o modelo falhar por sobrecarga, limite de uso ou indisponibilidade.">
        {ROLES.map(([role, label]) => (
          <Row key={role} label={`Reserva do ${label.toLowerCase()}`} changed={changedIn("fallback", role)} fileValue={base.models.fallback[role] || "sem reserva"}>
            {optional("Reserva", "fallback", role, withVision, "Sem reserva")}
          </Row>
        ))}
      </Card>

      <Card title="Modelo por tarefa" sub="Para usar um modelo diferente numa etapa. Sem escolha, ela segue o principal ou o rápido.">
        {info.tasks.map((t) => (
          <Row key={t} label={TASK_LABELS[t] ?? t} hint={info.image_tasks.includes(t) ? "Precisa de um modelo que leia imagens." : undefined}
            changed={changedIn("tasks", t)} fileValue={base.models.tasks[t] || "segue o padrão"}>
            {optional("Tarefa", "tasks", t, info.image_tasks.includes(t) ? withVision : info.options, "Segue o padrão")}
          </Row>
        ))}
      </Card>

      <Card title="Provedores no seletor" sub="O que aparece em “Provedor” na barra de execução e os modelos que ele preenche. O provedor do modelo principal aparece sempre.">
        {Object.entries(providers).map(([id, p]) => {
          const b = base.panel.providers[id];
          const keyed = info.keyed_providers.includes(id);
          const own = withVision.filter((o) => o.provider === id);
          return (
            <div key={id} className="space-y-2 px-5 py-3">
              <div className="flex flex-wrap items-center gap-3">
                <Switch on={p.enabled} onChange={(v) => setProvider(id, { enabled: v })} label={`Mostrar ${p.label || id} no seletor`} />
                <input value={p.label} maxLength={40} onChange={(e) => setProvider(id, { label: e.target.value })} aria-label={`Nome do provedor ${id}`}
                  className={`w-44 rounded-md border px-2 py-1 text-sm font-medium outline-none focus:border-blueprint ${p.label !== b?.label ? "border-warn bg-[#fdf6e4]" : "border-line"}`} />
                <span className="text-[12px] text-muted">{p.enabled ? "no seletor" : "fora do seletor"}</span>
                {!same(p, b) && <ChangedBadge fileValue={`${b?.label}, ${b?.enabled ? "no seletor" : "fora do seletor"}, ${b?.main} e ${b?.fast}`} />}
                {!keyed && <span className="flex items-center gap-1 text-[12px] text-warn"><AlertTriangle size={12} />sem credencial: {(info.credentials[id] ?? []).join(", ")}</span>}
              </div>
              <div className="flex flex-wrap gap-2 pl-12">
                {ROLES.map(([role, label]) => <span key={role}>{combo(label, p[role], b?.[role] ?? "", own, (v) => setProvider(id, { [role]: v.includes(":") ? v : `${id}:${v}` }))}</span>)}
              </div>
            </div>
          );
        })}
      </Card>

      {iara && iaraBase && (
        <Card title="Envio pela IARA" sub="Só vale quando o modelo é da IARA. Mude se o backend recusar o formato padrão.">
          <Row label="Formato da resposta" hint="Como a IARA é instruída a devolver os dados da análise." changed={iara.json_mode !== iaraBase.json_mode} fileValue={JSON_MODES[iaraBase.json_mode]}>
            <select value={iara.json_mode} onChange={(e) => setIara({ json_mode: e.target.value })} className={selectClass(iara.json_mode !== iaraBase.json_mode)} aria-label="Formato da resposta">
              {Object.entries(JSON_MODES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Row>
          <Row label="Envio de PDF" hint="Extrair o texto perde o que só existe como imagem no PDF." changed={iara.pdf_mode !== iaraBase.pdf_mode} fileValue={PDF_MODES[iaraBase.pdf_mode]}>
            <select value={iara.pdf_mode} onChange={(e) => setIara({ pdf_mode: e.target.value })} className={selectClass(iara.pdf_mode !== iaraBase.pdf_mode)} aria-label="Envio de PDF">
              {Object.entries(PDF_MODES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Row>
        </Card>
      )}
    </div>
  );
}
