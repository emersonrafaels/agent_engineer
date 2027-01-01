import { AlertTriangle, ArrowLeft, CircleCheck, CircleX, FileSpreadsheet, FolderOpen, GraduationCap, ListChecks, Loader2, Upload, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type InputHTMLAttributes, type ReactNode } from "react";
import { api, type AppSettings, type ImportInspection, type ImportMappingInput, type ImportReport } from "../api";
import { brl, REC } from "../format";
import { ImportMapping } from "./ImportMapping";
import { ImportTutorial } from "./ImportTutorial";
import { InfoBox } from "./ui/InfoBox";
import { InfoTip } from "./ui/Tooltip";

interface Props {
  config: AppSettings;
  close: () => void;
  /** volta para o cadastro de um chamado (sem ele, o botão não aparece) */
  single?: () => void;
  /** chamados criados: a lista recarrega e marca estes */
  imported: (ids: string[], batch: string) => void;
  /** texto do botão final e o que fazer com o lote criado */
  doneLabel?: string;
  doneHint?: ReactNode;
}

// só o que o lote usa: orçamentos (Excel) e fotos/documentos; o resto da pasta não é enviado
const SUPPORTED = /\.(xlsx|xlsm|jpe?g|png|webp|pdf)$/i;
const CHUNK_FILES = 40;
const CHUNK_BYTES = 40 * 1024 * 1024;

const field = "w-full rounded-md border border-line bg-sheet px-2.5 py-1.5 disabled:opacity-60";
const fileInput = "mt-2 block w-full text-sm file:mr-3 file:rounded-md file:border-0 file:bg-blueprint-soft file:px-3 file:py-1.5 file:text-blueprint";
const dirProps = { webkitdirectory: "", directory: "" } as unknown as InputHTMLAttributes<HTMLInputElement>;

const relPath = (f: File) => (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name;
const mb = (n: number) => `${(n / 1024 / 1024).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} MB`;
const dmy = (d: string | null) => (d ? d.split("-").reverse().join("/") : "—");

const STEPS = ["Arquivos", "De-para das colunas", "Conferência", "Lote cadastrado"];

/** Cadastro de vários chamados de uma vez: a planilha da pessoa, o de-para das colunas, a conferência linha a linha e a gravação. */
export function BatchImport({ config, close, single, imported, doneLabel = "Ver na lista", doneHint }: Props) {
  const [manifest, setManifest] = useState<File | null>(null);
  const [folder, setFolder] = useState<File[]>([]);
  const [baseDir, setBaseDir] = useState("");
  const [batch, setBatch] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [progress, setProgress] = useState<[number, number] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [onlyProblems, setOnlyProblems] = useState(false);
  const [found, setFound] = useState<ImportInspection | null>(null);
  const [checking, setChecking] = useState(0);
  const [tutorial, setTutorial] = useState(false);
  const token = useRef<string | null>(null);
  const uploaded = useRef(false);
  // ajustes do de-para vão um por vez, na ordem em que a pessoa fez: o último é o que fica gravado
  const queue = useRef<Promise<void>>(Promise.resolve());
  const lastChange = useRef(0);
  const saved = useRef<ImportInspection | null>(null); // o último de-para que o servidor aceitou
  const local = config.import_local_paths !== false;

  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && !busy && !tutorial && cancel();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  });

  const files = useMemo(() => folder.filter((f) => SUPPORTED.test(f.name) && !f.name.startsWith("~$")), [folder]);
  const size = files.reduce((a, f) => a + f.size, 0);
  const root = folder[0] ? relPath(folder[0]).split("/")[0] : "";

  const closeTutorial = useCallback(() => setTutorial(false), []);

  const cancel = () => {
    if (report?.committed) return imported(report.created, report.batch); // já gravou: fechar também leva ao lote
    if (token.current) api.importCancel(token.current).catch(() => undefined);
    close();
  };

  /** Lê a planilha e propõe o de-para. */
  const readSheet = async () => {
    setError(null);
    if (!manifest) return setError("Escolha os dados do lote (Excel ou CSV).");
    if (!files.length && !baseDir.trim()) return setError(local ? "Escolha a pasta do lote ou informe a pasta base no servidor." : "Escolha a pasta do lote.");
    try {
      setBusy("Lendo os dados do lote…");
      if (token.current) await api.importCancel(token.current).catch(() => undefined);
      const data = new FormData();
      data.set("manifest", manifest);
      data.set("base_dir", baseDir.trim());
      data.set("batch", batch.trim());
      const start = await api.importStart(data);
      token.current = start.token;
      uploaded.current = false;
      if (!batch.trim()) setBatch(start.batch);
      saved.current = start;
      setFound(start);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const remap = (m: ImportMappingInput) => {
    const id = token.current;
    if (!id) return;
    setError(null);
    setChecking((n) => n + 1);
    const change = ++lastChange.current;
    // a escolha aparece na hora: o próximo ajuste parte dela, sem esperar a conferência do servidor
    const { columns, fixed } = m;
    if (columns) {
      setFound((f) => f && { ...f, fields: f.fields.map((x) => ({ ...x, column: columns[x.name] ?? null, fixed: fixed?.[x.name] || null })) });
    }
    queue.current = queue.current
      .then(() => api.importMapping(id, m))
      .then((r) => { saved.current = r; }, (e) => setError((e as Error).message))
      .then(() => { if (change === lastChange.current) setFound(saved.current); })
      .finally(() => setChecking((n) => n - 1));
  };

  /** Envia os arquivos (uma vez) e confere cada linha com o de-para escolhido. */
  const preview = async () => {
    const id = token.current;
    if (!id) return;
    setError(null);
    try {
      // arquivos em blocos: pastas grandes não estouram o limite de campos por requisição
      let sent = 0;
      setProgress([0, files.length]);
      for (let i = 0; !uploaded.current && i < files.length;) {
        const chunk = new FormData();
        let bytes = 0, n = 0;
        while (i < files.length && n < CHUNK_FILES && (n === 0 || bytes + files[i].size <= CHUNK_BYTES)) {
          chunk.append("files", files[i], files[i].name);
          chunk.append("paths", relPath(files[i]));
          bytes += files[i].size; n++; i++;
        }
        setBusy(`Enviando arquivos (${sent + n} de ${files.length})…`);
        await api.importFiles(id, chunk);
        sent += n;
        setProgress([sent, files.length]);
      }
      uploaded.current = true;
      setBusy("Conferindo cada linha…");
      setReport(await api.importPlan(id));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
      setProgress(null);
    }
  };

  const commit = async () => {
    if (!token.current) return;
    setError(null);
    setBusy("Cadastrando o lote…");
    try {
      setReport(await api.importCommit(token.current));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const valid = report?.rows.filter((r) => r.ok).length ?? 0;
  const withErrors = report ? report.rows.length - valid : 0;
  const withWarnings = report?.rows.filter((r) => r.ok && r.warnings.length).length ?? 0;
  const rows = report ? report.rows.filter((r) => !onlyProblems || !r.ok || r.warnings.length) : [];

  const step = report?.committed ? 3 : report ? 2 : found ? 1 : 0;

  return (
    <div role="dialog" aria-modal="true" aria-labelledby="titulo-lote" className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-ink/60 p-6">
      <div className="w-full max-w-5xl rounded-2xl bg-sheet shadow-2xl">
        <header className="flex items-center justify-between gap-4 border-b border-line px-6 py-4">
          <div>
            <h2 id="titulo-lote" className="largo text-xl font-bold">Novo lote de chamados</h2>
            <ol className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[13px]">
              {STEPS.map((s, i) => (
                <li key={s} aria-current={i === step ? "step" : undefined} className={i === step ? "font-semibold text-blueprint" : "text-muted"}>{i + 1}. {s}</li>
              ))}
            </ol>
          </div>
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => setTutorial(true)} className="flex items-center gap-1.5 whitespace-nowrap rounded-lg bg-blueprint-soft px-3 py-1.5 text-sm font-semibold text-blueprint hover:bg-blueprint-soft/70">
              <GraduationCap size={16} /> Ver tutorial
            </button>
            {single && !report?.committed && (
              <button type="button" onClick={single} disabled={!!busy} className="rounded-lg border border-line px-3 py-1.5 text-sm hover:border-ink/25">Cadastrar um chamado</button>
            )}
            <button type="button" aria-label="Fechar" onClick={cancel} disabled={!!busy} className="rounded-full p-1.5 hover:bg-paper"><X size={18} /></button>
          </div>
        </header>

        {!report && found ? (
          <div className="grid gap-4 px-6 py-5">
            <ImportMapping found={found} checking={checking > 0} disabled={!!busy} change={remap} />
            {progress && progress[1] > 0 && (
              <div className="h-1.5 rounded-full bg-paper"><div className="h-1.5 rounded-full bg-blueprint transition-[width]" style={{ width: `${(100 * progress[0]) / progress[1]}%` }} /></div>
            )}
          </div>
        ) : !report ? (
          <div className="grid gap-5 px-6 py-5 text-sm">
            <InfoBox id="lote-como" title="Como montar o lote">
              1. Use a <b>sua planilha</b>, com uma linha por chamado: os nomes das colunas podem ser outros. Se preferir, baixe o modelo.
              2. Cada linha precisa dizer onde estão os arquivos: o caminho do orçamento ou o nome da pasta do chamado dentro da pasta do lote (ex.: <code>SF-123</code>).
              3. No próximo passo você confere o <b>de-para das colunas</b>. Nada é gravado antes da conferência linha a linha.
            </InfoBox>

            <section className="grid gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-dashed border-line p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 font-medium">
                    1. Dados do lote <span className="text-bad" aria-hidden>*</span>
                    <InfoTip text="Excel (.xlsx) ou CSV, com qualquer nome de coluna. Precisa ter: categoria, sintoma, descrição do problema, agência (nome ou número do ponto) e onde está o orçamento (o arquivo ou a pasta do chamado). A esteira pode ser a mesma para todos. Recomendado: data de abertura, que define a ordem do backtest." label="Ajuda: dados do lote" size={13} />
                  </span>
                  <a href="/api/imports/template" download="modelo_lote_chamados_atest.xlsx" className="flex items-center gap-1.5 text-blueprint hover:underline">
                    <FileSpreadsheet size={15} /> Baixar modelo dos dados
                  </a>
                </div>
                <input type="file" accept=".xlsx,.xlsm,.csv" aria-label="Dados do lote" onChange={(e) => setManifest(e.target.files?.[0] ?? null)} className={fileInput} />
              </div>

              <div className="rounded-xl border border-dashed border-line p-4">
                <span className="flex items-center gap-1.5 font-medium">
                  2. Pasta do lote <span className="text-[12px] font-normal text-muted">orçamentos, fotos e documentos</span>
                  <InfoTip text="Escolha a pasta raiz: o navegador envia os Excel, JPG, PNG, WEBP e PDF que estão dentro dela (subpastas incluídas), cada um com o caminho relativo. Os caminhos dos dados do lote são procurados entre eles." label="Ajuda: pasta do lote" size={13} />
                </span>
                <label className="mt-2 flex cursor-pointer items-center gap-2 rounded-md bg-blueprint-soft px-3 py-1.5 text-blueprint hover:bg-blueprint-soft/70">
                  <FolderOpen size={15} /> {folder.length ? "Trocar a pasta" : "Escolher a pasta…"}
                  <input type="file" multiple {...dirProps} className="sr-only" onChange={(e) => setFolder([...(e.target.files ?? [])])} />
                </label>
                {folder.length > 0 && (
                  <p className="mt-2 text-[12px] text-muted">
                    <b className="text-ink">{root}</b>: {files.length} arquivo(s) para enviar ({mb(size)})
                    {folder.length > files.length && `, ${folder.length - files.length} de outro tipo ignorado(s)`}
                  </p>
                )}
              </div>
            </section>

            <section className="grid gap-4 md:grid-cols-2">
              <label>
                <span className="mb-1 flex items-center gap-1.5 font-medium">Nome do lote <span className="text-[12px] font-normal text-muted">opcional</span>
                  <InfoTip text="Fica gravado em cada chamado: serve para achar o lote na lista e para escolher os chamados do backtest." label="Ajuda: nome do lote" size={13} />
                </span>
                <input value={batch} onChange={(e) => setBatch(e.target.value)} maxLength={80} placeholder="Ex.: Backtest SETA set/2026" className={field} />
              </label>
              {local && (
                <label>
                  <span className="mb-1 flex items-center gap-1.5 font-medium">Pasta base no servidor <span className="text-[12px] font-normal text-muted">opcional</span>
                    <InfoTip text="Para arquivos que já estão na máquina onde o Atest.AI roda: caminhos relativos dos dados do lote partem desta pasta; caminhos absolutos (C:\...) funcionam sem ela. Os arquivos da pasta escolhida no navegador têm prioridade." label="Ajuda: pasta base" size={13} />
                  </span>
                  <input value={baseDir} onChange={(e) => setBaseDir(e.target.value)} maxLength={500} placeholder="Ex.: D:\lotes\setembro" className={field} />
                </label>
              )}
            </section>
          </div>
        ) : (
          <div className="grid gap-4 px-6 py-5 text-sm">
            {report.committed ? (
              <InfoBox tone="tip" title={`${report.created.length} chamado(s) criado(s) no lote “${report.batch}”`}>
                {doneHint ?? <>Os ids seguem a ordem de abertura. Para analisar, marque-os na lista; para medir o lote, use <b>Validação › Backtest › Executar lote</b>.</>}
                {withErrors > 0 && <> {withErrors} linha(s) com erro ficaram de fora.</>}
              </InfoBox>
            ) : (
              <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
                <span className="flex items-center gap-1.5 font-semibold text-ok"><CircleCheck size={16} /> {valid} pronto(s) para cadastrar</span>
                {withErrors > 0 && <span className="flex items-center gap-1.5 font-semibold text-bad"><CircleX size={16} /> {withErrors} com erro (fica(m) de fora)</span>}
                {withWarnings > 0 && <span className="flex items-center gap-1.5 text-warn"><AlertTriangle size={16} /> {withWarnings} com aviso</span>}
                <span className="text-muted">lote “{report.batch}” · {report.uploaded_files} arquivo(s) enviados</span>
                <label className="ml-auto flex items-center gap-1.5 text-muted">
                  <input type="checkbox" checked={onlyProblems} onChange={(e) => setOnlyProblems(e.target.checked)} className="accent-[var(--color-blueprint)]" /> só linhas com erro ou aviso
                </label>
              </div>
            )}
            <div className="max-h-[55vh] overflow-auto rounded-lg border border-line">
              <table className="w-full min-w-[900px] text-[13px]">
                <thead className="sticky top-0 bg-paper text-left text-muted">
                  <tr>
                    <th className="px-3 py-2 font-medium">Linha</th>
                    <th className="px-3 py-2 font-medium">{report.committed ? "Chamado" : "Referência"}</th>
                    <th className="px-3 py-2 font-medium">Abertura</th>
                    <th className="px-3 py-2 font-medium">Classificação</th>
                    <th className="px-3 py-2 font-medium">Agência</th>
                    <th className="px-3 py-2 text-right font-medium">Orçamento</th>
                    <th className="px-3 py-2 text-right font-medium">Fotos / docs</th>
                    <th className="px-3 py-2 font-medium">Situação</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.line} className={`border-t border-line/70 align-top ${r.ok ? "" : "bg-[#fbefed]/60"}`}>
                      <td className="px-3 py-2 tabular-nums text-muted">{r.line}</td>
                      <td className="px-3 py-2">
                        {r.ticket_id ? <span className="font-medium tabular-nums text-blueprint">{r.ticket_id}</span> : null}
                        <div className={r.ticket_id ? "text-[12px] text-muted" : ""}>{r.ref || "—"}</div>
                      </td>
                      <td className="px-3 py-2 tabular-nums">
                        {dmy(r.opened_on)}
                        {r.closed_on && <div className="text-[12px] text-muted">encerrado {dmy(r.closed_on)}</div>}
                      </td>
                      <td className="px-3 py-2">
                        {r.category_label ? <>{r.workstream} · {r.category_label}<div className="text-[12px] text-muted">{r.symptom_label}</div></> : "—"}
                      </td>
                      <td className="px-3 py-2">{r.branch || "—"}</td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {r.quote_total !== null ? brl(r.quote_total) : "—"}
                        {r.quote_file && <div className="text-[12px] text-muted">{r.quote_file}{r.n_items ? ` · ${r.n_items} itens` : ""}</div>}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">{r.ok ? `${r.n_photos} / ${r.n_documents}` : "—"}</td>
                      <td className="px-3 py-2">
                        {r.ok
                          ? <span className="flex items-center gap-1 text-ok"><CircleCheck size={14} /> {report.committed ? "criado" : "ok"}</span>
                          : <span className="flex items-center gap-1 font-medium text-bad"><CircleX size={14} /> erro</span>}
                        {r.actual_decision && <div className="text-[12px] text-muted">decisão real: {REC[r.actual_decision].short}</div>}
                        <ul className="mt-0.5 space-y-0.5 text-[12px]">
                          {r.errors.map((e, i) => <li key={`e${i}`} className="text-bad">{e}</li>)}
                          {r.warnings.map((w, i) => <li key={`w${i}`} className="text-warn">{w}</li>)}
                        </ul>
                      </td>
                    </tr>
                  ))}
                  {!rows.length && <tr><td colSpan={8} className="px-3 py-6 text-center text-muted">Nenhuma linha com erro ou aviso.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        )}

        <footer className="flex items-center justify-between gap-3 border-t border-line px-6 py-4">
          <span role="alert" className="text-sm text-bad">{error ?? (busy && <span className="flex items-center gap-2 text-muted"><Loader2 size={15} className="animate-spin" /> {busy}</span>)}</span>
          <div className="flex gap-2">
            {!report && found && (
              <>
                <button type="button" onClick={() => { setFound(null); setError(null); }} disabled={!!busy || checking > 0} className="flex items-center gap-1.5 rounded-lg border border-line px-4 py-2"><ArrowLeft size={15} /> Trocar os arquivos</button>
                <button type="button" onClick={preview} disabled={!!busy || checking > 0 || found.missing.length > 0} className="flex items-center gap-2 rounded-lg bg-blueprint px-4 py-2 font-semibold text-white disabled:opacity-50">
                  {busy ? <Loader2 size={16} className="animate-spin" /> : <ListChecks size={16} />} Conferir os dados
                </button>
              </>
            )}
            {!report && !found && (
              <>
                <button type="button" onClick={cancel} disabled={!!busy} className="rounded-lg border border-line px-4 py-2">Cancelar</button>
                <button type="button" onClick={readSheet} disabled={!!busy || !manifest} className="flex items-center gap-2 rounded-lg bg-blueprint px-4 py-2 font-semibold text-white disabled:opacity-50">
                  {busy ? <Loader2 size={16} className="animate-spin" /> : <Upload size={16} />} Continuar
                </button>
              </>
            )}
            {report && !report.committed && (
              <>
                <button type="button" onClick={() => setReport(null)} disabled={!!busy} className="flex items-center gap-1.5 rounded-lg border border-line px-4 py-2"><ArrowLeft size={15} /> Voltar ao de-para</button>
                <button type="button" onClick={commit} disabled={!!busy || !valid} className="flex items-center gap-2 rounded-lg bg-blueprint px-4 py-2 font-semibold text-white disabled:opacity-50">
                  {busy ? <Loader2 size={16} className="animate-spin" /> : <Upload size={16} />} Cadastrar lote com {valid} chamado(s)
                </button>
              </>
            )}
            {report?.committed && (
              <button type="button" onClick={() => imported(report.created, report.batch)} className="rounded-lg bg-blueprint px-4 py-2 font-semibold text-white">{doneLabel}</button>
            )}
          </div>
        </footer>
      </div>
      {tutorial && <ImportTutorial config={config} step={step} onClose={closeTutorial} />}
    </div>
  );
}
