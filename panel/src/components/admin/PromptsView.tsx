import { ChevronDown } from "lucide-react";
import type { AdminPrompts } from "../../api";
import { TASK_LABELS } from "../../format";
import { InfoBox } from "../ui/InfoBox";

/** Configuração › Prompts: os textos em uso, só para leitura. */
export function PromptsView({ prompts, tasks }: { prompts: AdminPrompts; tasks: string[] }) {
  const items: [string, string][] = [["engineer", "Instrução comum a todas as tarefas"], ...tasks.map((t): [string, string] => [t, TASK_LABELS[t] ?? t])];
  return (
    <div className="space-y-4">
      <InfoBox title="Só leitura">
        Estas são as instruções que o modelo recebe em cada tarefa (versão <b>{prompts.version}</b>). Para mudar, edite <span className="font-mono">config/prompts.toml</span>, suba a versão, rode a Validação e reinicie o painel.
      </InfoBox>
      {items.filter(([k]) => prompts[k]?.trim()).map(([k, label]) => (
        <details key={k} className="group rounded-xl border border-line bg-sheet">
          <summary className="flex cursor-pointer list-none items-center gap-2 px-5 py-3 font-semibold">
            <ChevronDown size={16} className="text-muted transition group-open:rotate-180" /> {label}
            <span className="font-mono text-[11px] font-normal text-muted">{k}</span>
          </summary>
          <pre className="max-h-[520px] overflow-auto whitespace-pre-wrap border-t border-line px-5 py-4 font-sans text-[13px] leading-relaxed">{prompts[k].trim()}</pre>
        </details>
      ))}
    </div>
  );
}
