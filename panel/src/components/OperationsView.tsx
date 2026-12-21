import { AlertTriangle, ChevronRight, Loader2, RefreshCw, Search, ThumbsDown, ThumbsUp } from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, type FeedbackHistory as History, type RunSummary, type OperationsView as M } from "../api";
import { brl, brl4, pct, REC, TASK_LABELS, findingLabel } from "../format";
import { InfoTip, Tooltip } from "./ui/Tooltip";
import { InfoBox } from "./ui/InfoBox";
import { Card, Kpi, Meter, ago } from "./ui/Panel";
import { ViewerExport } from "./ViewerExport";

const PAGE = 8;

export type OpsTab = "summary" | "feedback" | "cost" | "runs";
/** Troca a aba da Operação de fora (o tour usa para mostrar o alvo de cada passo). */
export const OPS_TAB_EVENT = "atest:ops-tab";
const TAB_KEY = "atest.ops.tab";
const TABS: { id: OpsTab; label: string }[] = [
  { id: "summary", label: "Resumo" },
  { id: "feedback", label: "Feedback das pessoas analistas" },
  { id: "cost", label: "Custo e desempenho" },
  { id: "runs", label: "Execuções" },
];
const loadTab = (): OpsTab => {
  try { const t = sessionStorage.getItem(TAB_KEY); return TABS.some((x) => x.id === t) ? (t as OpsTab) : "summary"; } catch { return "summary"; }
};

/**
 * Operação, em quatro assuntos: o que o Atest.AI produziu (resumo), como as pessoas analistas reagiram (feedback),
 * quanto custou e quanto demorou (custo e desempenho) e o registro técnico de cada execução.
 */
export function OperationsView({ openRun }: { openRun: (id: string, ticket?: string) => void }) {
  const [m, setM] = useState<M | null>(null);
  const [history, setHistory] = useState<History | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [updated, setUpdated] = useState<Date | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTabState] = useState<OpsTab>(loadTab);
  const [runsFilter, setRunsFilter] = useState<RunFilter>("all");
  const [, tick] = useState(0);

  const setTab = useCallback((t: OpsTab) => {
    setTabState(t);
    try { sessionStorage.setItem(TAB_KEY, t); } catch { /* armazenamento indisponível */ }
  }, []);
  const showErrors = () => { setRunsFilter("errors"); setTab("runs"); };

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // o histórico não derruba a tela: se a rota falhar, o card mostra o aviso e o resto carrega
      const [mm, rr, hh] = await Promise.all([api.metrics(), api.runs(), api.feedbackHistory().catch(() => null)]);
      setM(mm);
      setRuns(rr);
      setHistory(hh);
      setUpdated(new Date());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { const t = window.setInterval(() => tick((n) => n + 1), 30000); return () => window.clearInterval(t); }, []);
  useEffect(() => {
    const h = (e: Event) => { const t = (e as CustomEvent<OpsTab>).detail; if (TABS.some((x) => x.id === t)) setTab(t); };
    window.addEventListener(OPS_TAB_EVENT, h);
    return () => window.removeEventListener(OPS_TAB_EVENT, h);
  }, [setTab]);

  if (!m) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 text-muted">
        {error ? <><AlertTriangle className="text-bad" /> <span>{error}</span><button onClick={load} className="rounded-lg border border-line bg-sheet px-3 py-1.5 text-sm">Tentar de novo</button></> : <Loader2 className="animate-spin" />}
      </div>
    );
  }

  const decided = m.feedback_agreement.total;
  const acceptRate = decided ? (m.feedback_agreement.accepted ?? 0) / decided : null;
  const nRunErrors = runs.filter((e) => e.errors && Object.keys(e.errors).length).length;
  const badge: Partial<Record<OpsTab, { n: number; tone: string; label: string }>> = {
    feedback: m.unfounded_findings.length ? { n: m.unfounded_findings.reduce((s, x) => s + x.n, 0), tone: "bg-warn", label: "apontamentos contestados" } : undefined,
    runs: nRunErrors ? { n: nRunErrors, tone: "bg-bad", label: "execuções com erro" } : undefined,
  };

  return (
    <div className="mx-auto max-w-[1180px] space-y-6 px-6 py-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="largo text-[28px] font-bold">Operação</h2>
          <p className="text-sm text-muted">Tudo o que já passou pelo Atest.AI neste ambiente, lido do banco.</p>
        </div>
        <div className="flex items-center gap-3 text-sm">
          {updated && <span className="text-muted">Atualizado {ago(updated)}</span>}
          <ViewerExport />
          <button onClick={load} disabled={loading} className="flex items-center gap-1.5 rounded-lg border border-line bg-sheet px-3 py-1.5 font-medium hover:bg-paper disabled:opacity-60">
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} /> Atualizar
          </button>
        </div>
      </div>
      {error && <p className="text-sm text-bad">{error}</p>}

      <nav className="flex gap-1 overflow-x-auto border-b border-line" role="tablist" aria-label="Assuntos da operação">
        {TABS.map((t) => {
          const b = badge[t.id];
          return (
            <button key={t.id} role="tab" id={`ops-tab-${t.id}`} aria-controls={`ops-panel-${t.id}`} aria-selected={tab === t.id} onClick={() => setTab(t.id)}
              className={`-mb-px flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2 text-[15px] transition-colors ${tab === t.id ? "border-blueprint font-semibold text-blueprint" : "border-transparent text-muted hover:text-ink"}`}>
              {t.label}
              {b && <span className={`rounded-full px-1.5 text-[11px] text-white ${b.tone}`} aria-label={`${b.n} ${b.label}`}>{b.n}</span>}
            </button>
          );
        })}
      </nav>

      <div role="tabpanel" id={`ops-panel-${tab}`} aria-labelledby={`ops-tab-${tab}`} className="@container/ops space-y-6">
        {tab === "summary" && <>
          <InfoBox id="operacao">Números acumulados de todas as execuções gravadas no banco. Execuções no modo simulado entram no volume, mas não no custo.</InfoBox>
          <section data-tour="ops-kpis" className="grid gap-3 @[30rem]/ops:grid-cols-2 @[58rem]/ops:grid-cols-4">
            <Kpi label="Pareceres emitidos" value={m.assessments.toLocaleString("pt-BR")} sub={`${m.tickets} chamados · ${m.runs} execuções`} />
            <Kpi label="Valor potencial divergente" value={brl(m.amount_at_issue)} sub="soma de todos os pareceres" help={<InfoTip term="amount" />} />
            <Kpi label="Aceite do parecer" value={acceptRate !== null ? pct(acceptRate) : "—"} tone={acceptRate === null ? undefined : acceptRate >= 0.8 ? "ok" : acceptRate >= 0.6 ? "warn" : "bad"}
              sub={<>{decided ? `${decided} decisões registradas` : "nenhuma decisão registrada"} · <TabLink onClick={() => setTab("feedback")}>ver feedback</TabLink></>}
              help={<InfoTip text="Percentual das decisões em que a pessoa analista aceitou o parecer como veio. Abaixo de 80% vale investigar os apontamentos contestados." />} />
            <Kpi label="Custo com a API" value={brl(m.cost_brl)} sub={<>US$ {m.cost_usd.toFixed(4)} · <TabLink onClick={() => setTab("cost")}>ver detalhes</TabLink></>} />
          </section>
          {m.with_errors !== null && m.with_errors > 0 && (
            <InfoBox tone="warn" title={`${m.with_errors} chamado${m.with_errors === 1 ? "" : "s"} terminou com erro`}>
              {pct(m.with_errors / (m.assessments + m.with_errors), 1)} das análises falharam (ex.: planilha ilegível ou falha na API).{" "}
              <TabLink onClick={showErrors}>Ver as execuções com erro</TabLink>
            </InfoBox>
          )}
          <section className="grid gap-5 @[52rem]/ops:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
            <Volume days={m.by_day} metric="n" />
            <Recommendations m={m} />
          </section>
        </>}

        {tab === "feedback" && <>
          <Decisions m={m} />
          <FeedbackHistoryCard history={history} openRun={openRun} />
        </>}

        {tab === "cost" && <>
          <section className="grid gap-3 @[30rem]/ops:grid-cols-2 @[58rem]/ops:grid-cols-4">
            <Kpi label="Custo com a API" value={brl(m.cost_brl)} sub={`US$ ${m.cost_usd.toFixed(4)}`} />
            <Kpi label="Custo médio por chamado" value={m.avg_cost_brl ? brl4(m.avg_cost_brl) : "—"} sub="só execuções no modo API"
              help={<InfoTip text="Custo total da API dividido pelos pareceres gerados no modo API." />} />
            <Kpi label="Tempo médio por parecer" value={m.avg_duration_s !== null ? `${m.avg_duration_s.toFixed(1)} s` : "—"} sub="do checklist ao parecer"
              help={<InfoTip text="Inclui a espera da API. No envio em lote, inclui a espera do lote." />} />
            <Kpi label="Chamadas ao modelo" value={m.by_task.reduce((s, t) => s + t.calls, 0).toLocaleString("pt-BR")} sub="só chamadas reais à API" />
          </section>
          <section className="grid gap-5 @[52rem]/ops:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
            <Volume days={m.by_day} metric="cost_brl" />
            <Workstreams m={m} />
          </section>
          <Tasks m={m} />
        </>}

        {tab === "runs" && <Runs key={runsFilter} runs={runs} openRun={openRun} initialFilter={runsFilter} />}
      </div>
    </div>
  );
}

function TabLink({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return <button onClick={onClick} className="font-medium text-blueprint underline-offset-2 hover:underline">{children}</button>;
}

// ---------------------------------------------------------------------------- volume por dia
function Volume({ days, metric }: { days: M["by_day"]; metric: "n" | "cost_brl" }) {
  const data = [...days].sort((a, b) => a.day.localeCompare(b.day)).slice(-30);
  const max = Math.max(...data.map((d) => d[metric]), metric === "n" ? 1 : 0.0001);
  const total = data.reduce((s, d) => s + d[metric], 0);
  const fmt = (v: number) => (metric === "n" ? v.toLocaleString("pt-BR") : brl4(v));
  const day = (s: string) => new Date(`${s}T12:00:00`).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
  return (
    <Card title={metric === "n" ? "Pareceres por dia" : "Custo por dia"} sub={data.length ? `Últimos ${data.length} dia${data.length === 1 ? "" : "s"} com atividade · total ${fmt(total)}` : undefined}>
      {data.length ? (
        <div className="flex h-40 items-end gap-1.5 border-b border-line">
          {data.map((d) => (
            <Tooltip key={d.day} className="relative flex h-full min-w-0 max-w-14 flex-1 flex-col justify-end" content={`${day(d.day)}: ${d.n} pareceres · ${brl4(d.cost_brl)}`}>
              <div className="flex h-full flex-col justify-end">
                {data.length <= 10 && <span className="mb-0.5 text-center text-[11px] font-medium tabular-nums">{metric === "n" ? d.n : brl(d.cost_brl)}</span>}
                <div className="rounded-t bg-[#2a78d6] transition-[height] duration-300 hover:bg-blueprint" style={{ height: `${Math.max(2, (100 * d[metric]) / max * 0.85)}%` }} />
                <span className="mt-1 truncate text-center text-[10px] tabular-nums text-muted">{day(d.day)}</span>
                <span className="sr-only">{fmt(d[metric])}</span>
              </div>
            </Tooltip>
          ))}
        </div>
      ) : <p className="text-sm text-muted">Sem atividade registrada ainda.</p>}
    </Card>
  );
}

// ---------------------------------------------------------------------------- custo por esteira
function Workstreams({ m }: { m: M }) {
  const max = Math.max(...m.cost_by_workstream.map((x) => x.cost_brl), 0.0001);
  return (
    <Card title="Custo por esteira" sub="Pareceres e custo da API, separados por SETA e SISR.">
      {m.cost_by_workstream.length ? (
        <ul className="space-y-3 text-sm">
          {m.cost_by_workstream.map((w) => (
            <li key={w.workstream}>
              <div className="mb-1 flex flex-wrap items-baseline justify-between gap-x-2">
                <span className={`rounded px-1.5 text-[12px] font-semibold ${w.workstream === "SETA" ? "bg-blueprint-soft text-blueprint" : "bg-[#ece6f6] text-lock"}`}>{w.workstream}</span>
                <span className="tabular-nums"><b>{brl4(w.cost_brl)}</b> <span className="text-muted">· {w.n} pareceres · média {brl4(w.avg_brl)}</span></span>
              </div>
              <Meter value={w.cost_brl} max={max} color={w.workstream === "SETA" ? "#2450b8" : "#6250d6"} />
            </li>
          ))}
        </ul>
      ) : <p className="text-sm text-muted">Sem custo de API registrado ainda.</p>}
    </Card>
  );
}

// ---------------------------------------------------------------------------- decisões
function Decisions({ m }: { m: M }) {
  const fb = Object.fromEntries(m.feedback.map((f) => [f.action, f.n])) as Record<string, number>;
  const decided = m.feedback_agreement.total;
  return (
    <Card tour="ops-feedback" title="Decisões da pessoa analista"
      sub="Como as pessoas analistas reagem aos pareceres. Apontamentos contestados são os primeiros candidatos a ajuste na régua ou nos prompts.">
      {decided ? (
        <div className="grid gap-6 @[44rem]/ops:grid-cols-2">
          <div>
            <div className="flex h-3 overflow-hidden rounded-full">
              {([["accept", "#008300"], ["adjust", "#2a78d6"], ["disagree", "#e34948"]] as const).map(([k, c]) => (
                <div key={k} style={{ width: `${(100 * (fb[k] ?? 0)) / decided}%`, background: c }} />
              ))}
            </div>
            <ul className="mt-3 space-y-1.5 text-sm">
              {([["accept", "Aceitos como vieram", "#008300"], ["adjust", "Ajustados (apontamentos corrigidos)", "#2a78d6"], ["disagree", "Discordâncias", "#e34948"]] as const).map(([k, l, c]) => (
                <li key={k} className="flex items-center gap-2"><i className="size-2.5 rounded-full" style={{ background: c }} />{l}
                  <b className="ml-auto tabular-nums">{fb[k] ?? 0}</b><span className="w-10 text-right tabular-nums text-muted">{pct((fb[k] ?? 0) / decided)}</span></li>
              ))}
            </ul>
            <p className="mt-3 text-[13px] text-muted">Em <b className="text-ink">{m.feedback_agreement.different_decision ?? 0}</b> casos a decisão final foi diferente da recomendação do Atest.AI.</p>
          </div>
          <div>
            <h4 className="mb-2 text-sm font-semibold">Apontamentos contestados</h4>
            {m.unfounded_findings.length ? (
              <ul className="space-y-2 text-sm">
                {[...m.unfounded_findings].sort((a, b) => b.n - a.n).map((a, i) => {
                  const max = m.unfounded_findings.reduce((s, x) => Math.max(s, x.n), 1);
                  return (
                    <li key={a.kind}>
                      <div className="mb-0.5 flex justify-between gap-2"><span>{findingLabel(a.kind)}{i === 0 && <span className="ml-1.5 rounded bg-[#fdf1dc] px-1 text-[10px] font-semibold uppercase text-warn">revisar primeiro</span>}</span><b className="tabular-nums">{a.n}</b></div>
                      <Meter value={a.n} max={max} color="#eda100" height={6} />
                    </li>
                  );
                })}
              </ul>
            ) : <p className="text-sm text-muted">Nenhum apontamento contestado até agora.</p>}
          </div>
        </div>
      ) : (
        <p className="text-sm text-muted">Nenhuma decisão registrada ainda. Elas aparecem aqui quando alguém registra a decisão no fim do parecer.</p>
      )}
    </Card>
  );
}

function Recommendations({ m }: { m: M }) {
  const total = m.by_recommendation.reduce((s, r) => s + r.n, 0);
  const sorted = [...m.by_recommendation].sort((a, b) => b.n - a.n);
  return (
    <Card title="Recomendações" sub={total ? `${total} pareceres` : undefined}>
      {total ? (
        <>
          <div className="flex h-3 overflow-hidden rounded-full">
            {sorted.map((r) => (
              <div key={r.recommendation} style={{ width: `${(100 * r.n) / total}%` }}>
                <Tooltip className="block h-full" content={`${REC[r.recommendation].label}: ${r.n} (${pct(r.n / total)})`}>
                  <div className="h-full" style={{ background: REC[r.recommendation].mark }} />
                </Tooltip>
              </div>
            ))}
          </div>
          <ul className="mt-3 space-y-1.5 text-sm">
            {sorted.map((r) => (
              <li key={r.recommendation} className="flex items-center gap-2">
                <i className="size-2.5 rounded-full" style={{ background: REC[r.recommendation].mark }} />{REC[r.recommendation].label}
                <b className="ml-auto tabular-nums">{r.n}</b><span className="w-10 text-right tabular-nums text-muted">{pct(r.n / total)}</span>
              </li>
            ))}
          </ul>
        </>
      ) : <p className="text-sm text-muted">Nenhum parecer ainda.</p>}
    </Card>
  );
}

// ---------------------------------------------------------------------------- histórico de feedbacks
type HistoryRow =
  | { type: "decision"; at: string; key: string; d: History["decisions"][number] }
  | { type: "finding"; at: string; key: string; f: History["findings"][number] };

const ACTION: Record<string, { label: string; cls: string }> = {
  accept: { label: "Aceitou", cls: "bg-[#e3f2ea] text-ok" },
  adjust: { label: "Ajustou", cls: "bg-blueprint-soft text-blueprint" },
  disagree: { label: "Discordou", cls: "bg-[#fbe6e5] text-bad" },
};

/** Tudo o que as pessoas analistas registraram (decisão do parecer e acertou/errou de cada apontamento), do mais novo ao mais antigo. */
function FeedbackHistoryCard({ history, openRun }: { history: History | null; openRun: (id: string, ticket?: string) => void }) {
  const [filter, setFilter] = useState<"all" | "decision" | "finding">("all");
  const [q, setQ] = useState("");
  const [shown, setShown] = useState(PAGE);
  const rows = useMemo<HistoryRow[]>(() => {
    if (!history) return [];
    return [
      ...history.decisions.map((d) => ({ type: "decision" as const, at: d.created_at, key: `d${d.id}`, d })),
      ...history.findings.map((f) => ({ type: "finding" as const, at: f.created_at, key: `f${f.id}`, f })),
    ].sort((a, b) => b.at.localeCompare(a.at));
  }, [history]);
  const text = (r: HistoryRow) => r.type === "decision"
    ? `${r.d.ticket_id} ${r.d.comment} ${r.d.author ?? ""} ${r.d.unfounded_findings.map(findingLabel).join(" ")}`
    : `${r.f.ticket_id} ${r.f.comment} ${r.f.author ?? ""} ${findingLabel(r.f.finding_kind)} ${r.f.finding_description}`;
  const list = rows.filter((r) => (filter === "all" || r.type === filter) && (!q || text(r).toLowerCase().includes(q.toLowerCase())));
  const n = { decision: history?.decisions.length ?? 0, finding: history?.findings.length ?? 0 };
  const when = (s: string) => new Date(s).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
  const open = (run: string | null, ticket: string) => run && openRun(run, ticket);

  return (
    <Card tour="ops-feedback-history" title="Histórico de feedbacks"
      sub="Tudo o que as pessoas analistas registraram, do mais novo ao mais antigo. Clique num item para abrir o parecer do chamado."
      aside={history && rows.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <div className="flex rounded-lg bg-paper p-0.5">
            {([["all", `Todos (${rows.length})`], ["decision", `Decisões (${n.decision})`], ["finding", `Apontamentos (${n.finding})`]] as const).map(([k, l]) => (
              <button key={k} onClick={() => { setFilter(k); setShown(PAGE); }} aria-pressed={filter === k}
                className={`rounded-md px-2.5 py-1 ${filter === k ? "bg-sheet font-semibold shadow-sm" : "text-muted hover:text-ink"}`}>{l}</button>
            ))}
          </div>
          <label className="flex items-center gap-1.5 rounded-lg border border-line px-2 py-1 focus-within:border-blueprint">
            <Search size={14} className="text-muted" />
            <input value={q} onChange={(e) => { setQ(e.target.value); setShown(PAGE); }} placeholder="Chamado, comentário ou autor" className="w-48 bg-transparent outline-none" />
          </label>
        </div>
      )}>
      {!history ? (
        <p className="text-sm text-muted">Não foi possível carregar o histórico. Clique em Atualizar para tentar de novo.</p>
      ) : !rows.length ? (
        <p className="text-sm text-muted">Nenhum feedback registrado ainda. Eles aparecem aqui quando alguém registra a decisão no fim do parecer ou marca um apontamento como certo ou errado.</p>
      ) : !list.length ? (
        <p className="text-sm text-muted">Nenhum feedback com este filtro.</p>
      ) : (
        <ul className="-mx-5 divide-y divide-line/70 border-t border-line/70">
          {list.slice(0, shown).map((r) => {
            const ticket = r.type === "decision" ? r.d.ticket_id : r.f.ticket_id;
            const run = r.type === "decision" ? r.d.run_id : r.f.run_id;
            const comment = r.type === "decision" ? r.d.comment : r.f.comment;
            const author = r.type === "decision" ? r.d.author : r.f.author;
            return (
              <li key={r.key}>
                <button onClick={() => open(run, ticket)} disabled={!run}
                  className="group grid w-full grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-x-3 px-5 py-2.5 text-left text-sm enabled:hover:bg-paper/60 disabled:cursor-default">
                  {r.type === "decision" ? (
                    <span className={`mt-0.5 w-[92px] rounded px-1.5 py-0.5 text-center text-[11px] font-semibold ${ACTION[r.d.action]?.cls ?? "bg-paper text-muted"}`}>{ACTION[r.d.action]?.label ?? r.d.action}</span>
                  ) : (
                    <span className={`mt-0.5 flex w-[92px] items-center justify-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-semibold ${r.f.verdict === "correct" ? "bg-[#e3f2ea] text-ok" : "bg-[#fbe6e5] text-bad"}`}>
                      {r.f.verdict === "correct" ? <ThumbsUp size={11} /> : <ThumbsDown size={11} />}{r.f.verdict === "correct" ? "Acertou" : "Errou"}
                    </span>
                  )}
                  <span className="min-w-0">
                    {r.type === "decision" ? (
                      <span className="block">
                        <b className="tabular-nums">Chamado {ticket}</b>
                        <span className="text-muted"> · decisão do parecer · Atest.AI: </span>{REC[r.d.atest_recommendation]?.label ?? r.d.atest_recommendation}
                        {r.d.final_decision && r.d.final_decision !== r.d.atest_recommendation && <><span className="text-muted"> → decisão final: </span><b>{REC[r.d.final_decision]?.label ?? r.d.final_decision}</b></>}
                      </span>
                    ) : (
                      <span className="block">
                        <b className="tabular-nums">Chamado {ticket}</b>
                        <span className="text-muted"> · apontamento {r.f.finding_index + 1}: </span>{findingLabel(r.f.finding_kind)}
                        {r.f.finding_description && <span className="block truncate text-[13px] text-muted">{r.f.finding_description}</span>}
                      </span>
                    )}
                    {r.type === "decision" && r.d.unfounded_findings.length > 0 && (
                      <span className="block text-[13px] text-muted">Não procedentes: {r.d.unfounded_findings.map(findingLabel).join(", ")}</span>
                    )}
                    {comment && <span className="mt-0.5 block text-[13px] italic">“{comment}”</span>}
                  </span>
                  <span className="flex items-center gap-2 text-right text-[12px] text-muted">
                    <span>{when(r.at)}{author && <span className="block">{author}</span>}</span>
                    {run && <ChevronRight size={16} className="transition group-hover:translate-x-0.5 group-hover:text-ink" />}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {list.length > shown && (
        <button onClick={() => setShown((s) => s + PAGE)} className="mt-3 w-full rounded-lg border border-line py-1.5 text-sm font-medium text-muted hover:bg-paper hover:text-ink">
          Mostrar mais ({list.length - shown})
        </button>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------------------- tarefas
function Tasks({ m }: { m: M }) {
  const [sort, setSort] = useState<"cost_usd" | "calls" | "avg_duration_s">("cost_usd");
  const rows = [...m.by_task].sort((a, b) => b[sort] - a[sort]);
  const totalCost = m.by_task.reduce((s, t) => s + t.cost_usd, 0) || 1;
  const th = (k: typeof sort, l: string) => (
    <th className="px-3 py-2 text-right font-medium">
      <button onClick={() => setSort(k)} className={`inline-flex items-center gap-0.5 ${sort === k ? "font-semibold text-ink" : "hover:text-ink"}`}>{l}{sort === k && " ↓"}</button>
    </th>
  );
  return (
    <Card tour="ops-tasks" title="Chamadas ao modelo por tarefa" sub="Clique no cabeçalho para ordenar. Só entram chamadas reais à API.">
      {rows.length ? (
        <div className="-mx-5 overflow-x-auto">
          <table className="w-full min-w-[820px] text-sm">
            <thead className="text-left text-[13px] text-muted">
              <tr>
                <th className="px-5 py-2 font-medium">Tarefa</th><th className="px-3 py-2 font-medium">Modelo</th>
                {th("calls", "Chamadas")}{th("avg_duration_s", "Latência média")}
                <th className="px-3 py-2 text-right font-medium">Tokens (entrada / saída)</th>
                <th className="px-3 py-2 text-right font-medium"><Tooltip content="Parte dos tokens de entrada lida do cache de prompt (mais barata)"><span className="cursor-help">Cache</span></Tooltip></th>
                <th className="px-3 py-2 text-right font-medium">Via lote</th>
                {th("cost_usd", "Custo")}
                <th className="w-32 px-5 py-2 font-medium">% do custo</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {rows.map((t) => {
                const cacheRate = t.input_tokens + t.cache_read_tokens ? t.cache_read_tokens / (t.input_tokens + t.cache_read_tokens) : 0;
                return (
                  <tr key={t.task + t.model} className="border-t border-line/70">
                    <td className="px-5 py-2">{TASK_LABELS[t.task] ?? t.task}</td><td className="px-3 py-2 text-[13px] text-muted">{t.model}</td>
                    <td className="px-3 py-2 text-right">{t.calls}</td><td className="px-3 py-2 text-right">{t.avg_duration_s.toFixed(1)} s</td>
                    <td className="px-3 py-2 text-right">{t.input_tokens.toLocaleString("pt-BR")} / {t.output_tokens.toLocaleString("pt-BR")}</td>
                    <td className="px-3 py-2 text-right">{pct(cacheRate)}</td>
                    <td className="px-3 py-2 text-right">{t.via_batch}</td>
                    <td className="px-3 py-2 text-right">US$ {t.cost_usd.toFixed(4)}</td>
                    <td className="px-5 py-2"><div className="flex items-center gap-2"><Meter value={t.cost_usd} max={totalCost} height={6} /><span className="w-9 text-right text-[12px] text-muted">{pct(t.cost_usd / totalCost)}</span></div></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : <p className="text-sm text-muted">Ainda não houve chamadas reais à API. Execuções no modo simulado não entram aqui.</p>}
    </Card>
  );
}

// ---------------------------------------------------------------------------- execuções
type RunFilter = "all" | "api" | "simulated" | "errors";

function Runs({ runs, openRun, initialFilter = "all" }: { runs: RunSummary[]; openRun: (id: string) => void; initialFilter?: RunFilter }) {
  const [filter, setFilter] = useState<RunFilter>(initialFilter);
  const [q, setQ] = useState("");
  const [shown, setShown] = useState(PAGE);
  const list = useMemo(() => runs.filter((e) =>
    (filter === "all" || (filter === "errors" ? e.errors && Object.keys(e.errors).length > 0 : e.mode === filter)) &&
    (!q || `${e.id} ${e.label ?? ""} ${e.tickets.join(" ")}`.toLowerCase().includes(q.toLowerCase()))), [runs, filter, q]);
  const nErr = runs.filter((e) => e.errors && Object.keys(e.errors).length).length;
  return (
    <Card tour="ops-runs" title="Execuções recentes" sub="Registro técnico de cada rodada: modo, fase, erros e custo. Clique numa execução para abrir os pareceres dela na Análise."
      aside={
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <div className="flex rounded-lg bg-paper p-0.5">
            {([["all", "Todas"], ["api", "API"], ["simulated", "Simulado"], ["errors", `Com erro${nErr ? ` (${nErr})` : ""}`]] as const).map(([k, l]) => (
              <button key={k} onClick={() => { setFilter(k); setShown(PAGE); }} aria-pressed={filter === k}
                className={`rounded-md px-2.5 py-1 ${filter === k ? "bg-sheet font-semibold shadow-sm" : "text-muted hover:text-ink"}`}>{l}</button>
            ))}
          </div>
          <label className="flex items-center gap-1.5 rounded-lg border border-line px-2 py-1 focus-within:border-blueprint">
            <Search size={14} className="text-muted" />
            <input value={q} onChange={(e) => { setQ(e.target.value); setShown(PAGE); }} placeholder="Execução ou chamado" className="w-36 bg-transparent outline-none" />
          </label>
        </div>
      }>
      {!list.length ? (
        <p className="text-sm text-muted">{runs.length ? "Nenhuma execução com este filtro." : "Nenhuma execução ainda. Analise um chamado para começar."}</p>
      ) : (
        <ul className="-mx-5 divide-y divide-line/70 border-t border-line/70">
          {list.slice(0, shown).map((e) => {
            const nErrors = e.errors ? Object.keys(e.errors).length : 0;
            return (
              <li key={e.id}>
                <button onClick={() => openRun(e.id)} className="group grid w-full grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1 px-5 py-2.5 text-left text-sm hover:bg-paper/60 md:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_auto_auto]">
                  <span className="min-w-0">
                    <span className="block truncate font-medium">{e.label || e.id}</span>
                    <span className="block text-[12px] text-muted">{new Date(e.created_at).toLocaleString("pt-BR")}{e.label ? ` · ${e.id}` : ""}</span>
                  </span>
                  <span className="hidden flex-wrap items-center gap-1.5 md:flex">
                    <span className={`rounded px-1.5 text-[11px] font-semibold ${e.mode === "api" ? "bg-blueprint-soft text-blueprint" : "bg-paper text-muted"}`}>{e.mode === "api" ? (e.batch_mode === "batch" ? "API em lote" : "API") : "Simulado"}</span>
                    <span className="text-[12px] text-muted">fase {e.phase} · {e.tickets.length} chamado{e.tickets.length === 1 ? "" : "s"}</span>
                    {e.status === "running" && <span className="flex items-center gap-1 text-[12px] text-blueprint"><Loader2 size={12} className="animate-spin" /> rodando</span>}
                  </span>
                  <span className="flex items-center gap-3 text-[13px] tabular-nums">
                    {e.evaluation && <Tooltip content="Recomendações iguais ao gabarito"><span className="cursor-help">gabarito <b>{e.evaluation.exact_recommendation}/{e.evaluation.n}</b></span></Tooltip>}
                    {nErrors > 0 && <Tooltip content={Object.entries(e.errors!).slice(0, 4).map(([t, msg]) => `${t}: ${msg}`).join(" · ")}><span className="flex cursor-help items-center gap-1 font-medium text-bad"><AlertTriangle size={13} />{nErrors}</span></Tooltip>}
                    <span className="w-20 text-right">{e.mode === "api" ? brl4(e.cost_brl) : "—"}</span>
                  </span>
                  <ChevronRight size={16} className="hidden text-muted transition group-hover:translate-x-0.5 group-hover:text-ink md:block" />
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {list.length > shown && (
        <button onClick={() => setShown((s) => s + PAGE)} className="mt-3 w-full rounded-lg border border-line py-1.5 text-sm font-medium text-muted hover:bg-paper hover:text-ink">
          Mostrar mais ({list.length - shown})
        </button>
      )}
    </Card>
  );
}
