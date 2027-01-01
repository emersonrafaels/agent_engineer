import {
  AlertTriangle, ArrowLeft, ArrowRight, CircleCheck, CircleX, FileSpreadsheet, FileText, Folder, FolderOpen, Image as ImageIcon, Play, X,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { AppSettings, Option } from "../api";

interface Props {
  config: AppSettings;
  /** passo do cadastro em que a pessoa está (0 a 3): o tutorial abre na explicação dele */
  step: number;
  onClose: () => void;
}

interface Slide {
  title: string;
  text: ReactNode;
  body: ReactNode;
}

/** Tela do tutorial em que cada passo do cadastro abre: arquivos, de-para, conferência e lote cadastrado. */
const OPEN_AT = [0, 5, 6, 7];

const link = "inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm font-medium text-blueprint hover:border-blueprint";
const control = "w-full rounded-md border border-line bg-sheet px-2.5 py-1.5";
const active = (o: Option) => o.enabled !== false;

/** Tutorial do cadastro em lote, em lightbox: a planilha, a pasta, o orçamento e o que fazer em cada passo da tela. */
export function ImportTutorial({ config, step, onClose }: Props) {
  const slides: Slide[] = [
    {
      title: "Você precisa de duas coisas",
      text: <>Uma <b>planilha</b> que lista os chamados e uma <b>pasta</b> com os arquivos deles. O Atest.AI junta as duas.</>,
      body: <Overview />,
    },
    {
      title: "A planilha: uma linha por chamado",
      text: <>Pode ser a sua, em Excel ou CSV, com até 2.000 chamados. Os nomes das colunas podem ser outros: você liga cada uma no passo 2.</>,
      body: <DataModel />,
    },
    {
      title: "Categoria, sintoma e local vêm do cadastro",
      text: <>É aqui que mais linhas dão erro. Escreva o nome como aparece abaixo; acento e maiúscula não importam.</>,
      body: <Accepted config={config} />,
    },
    {
      title: "A pasta: uma subpasta por chamado",
      text: <>Em cada subpasta ficam <b>um</b> Excel de orçamento, as fotos e os documentos. A planilha diz qual é a pasta de cada chamado.</>,
      body: <Folders />,
    },
    {
      title: "O Excel de orçamento de cada chamado",
      text: <>Uma linha por item cobrado. O total é calculado, e os dados do chamado já vêm da planilha do lote.</>,
      body: <Quote />,
    },
    {
      title: "Passo 2 da tela: de-para das colunas",
      text: <>O painel sugere de qual coluna vem cada campo. Confira principalmente as marcadas como <b className="text-warn">sugerida</b>.</>,
      body: <Mapping />,
    },
    {
      title: "Passo 3 da tela: conferência",
      text: <>Cada linha é testada com os arquivos e o orçamento, e nada foi gravado ainda. Linha com erro fica de fora; linha com aviso entra.</>,
      body: <Problems />,
    },
    {
      title: "Cadastre e execute quando quiser",
      text: <>Cadastrar só grava os chamados. A análise começa quando você clica em <b>Executar lote</b>.</>,
      body: <Finish />,
    },
  ];

  const [i, setI] = useState(OPEN_AT[step] ?? 0);
  const n = slides.length;
  const last = i === n - 1;
  const primary = useRef<HTMLButtonElement>(null);
  const content = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") return onClose();
      if (e.target instanceof HTMLSelectElement) return; // as setas trocam a opção, não a tela
      if (e.key === "ArrowRight") setI((k) => Math.min(n - 1, k + 1));
      else if (e.key === "ArrowLeft") setI((k) => Math.max(0, k - 1));
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [n, onClose]);
  useEffect(() => { primary.current?.focus(); content.current?.scrollTo(0, 0); }, [i]);

  const s = slides[i];
  return (
    <div role="dialog" aria-modal="true" aria-labelledby="tutorial-lote" className="fixed inset-0 z-[60] flex items-center justify-center bg-ink/70 p-4" onClick={onClose}>
      <div className="surgir flex h-[min(680px,94vh)] w-full max-w-5xl overflow-hidden rounded-2xl bg-sheet shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <nav aria-label="Telas do tutorial" className="hidden w-64 shrink-0 overflow-y-auto bg-ink p-5 text-white md:block">
          <p className="largo mb-4 text-lg font-bold leading-tight">Como cadastrar um lote</p>
          <ol className="space-y-1">
            {slides.map((sl, k) => (
              <li key={sl.title}>
                <button type="button" onClick={() => setI(k)} aria-current={k === i ? "step" : undefined}
                  className={`flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] leading-snug ${k === i ? "bg-white/15 font-semibold" : "text-white/75 hover:bg-white/10 hover:text-white"}`}>
                  <span className="w-3 shrink-0 tabular-nums">{k + 1}</span> {sl.title}
                </button>
              </li>
            ))}
          </ol>
        </nav>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex items-start justify-between gap-4 px-6 pt-5">
            <div>
              <h2 id="tutorial-lote" className="largo text-xl font-bold leading-tight">{s.title}</h2>
              <p className="mt-1.5 max-w-[62ch] text-[15px] leading-relaxed text-ink/85">{s.text}</p>
            </div>
            <button type="button" aria-label="Fechar tutorial" onClick={onClose} className="-mr-2 rounded-full p-1.5 text-muted hover:bg-paper hover:text-ink"><X size={18} /></button>
          </header>
          <div ref={content} className="min-h-0 flex-1 overflow-y-auto px-6 py-5 text-sm">{s.body}</div>
          <footer className="flex items-center justify-between gap-3 border-t border-line px-6 py-4">
            <span className="text-[13px] tabular-nums text-muted">{i + 1} de {n}</span>
            <div className="flex items-center gap-2">
              {i > 0 && <button type="button" onClick={() => setI(i - 1)} className="flex items-center gap-1.5 rounded-lg border border-line px-4 py-2 text-sm"><ArrowLeft size={15} /> Anterior</button>}
              <button type="button" ref={primary} onClick={() => (last ? onClose() : setI(i + 1))}
                className="flex items-center gap-1.5 rounded-lg bg-blueprint px-4 py-2 text-sm font-semibold text-white hover:bg-[#1d44a0]">
                {last ? "Voltar ao cadastro" : <>Próximo <ArrowRight size={15} /></>}
              </button>
            </div>
          </footer>
        </div>
      </div>
    </div>
  );
}

// ============================================================================ peças das ilustrações
/** Planilha de exemplo, com as letras das colunas e os números das linhas como no Excel. */
function Sheet({ header, rows, mark = [] }: { header: string[]; rows: ReactNode[][]; mark?: number[] }) {
  const cell = "border border-line px-2.5 py-1.5 whitespace-nowrap";
  return (
    <div className="overflow-x-auto rounded-lg border border-line">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr className="bg-paper text-center text-[11px] text-muted">
            <th className="w-8 border border-line" />
            {header.map((_, i) => <th key={i} className="border border-line py-0.5 font-normal">{String.fromCharCode(65 + i)}</th>)}
          </tr>
        </thead>
        <tbody>
          {[header, ...rows].map((r, l) => (
            <tr key={l}>
              <td className="border border-line bg-paper text-center text-[11px] text-muted">{l + 1}</td>
              {r.map((c, i) => <td key={i} className={`${cell} ${l === 0 ? "font-semibold" : ""} ${mark.includes(i) ? "bg-blueprint-soft" : ""}`}>{c}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Line({ level = 0, icon: Icon, children, note, mark }: { level?: number; icon: typeof Folder; children: ReactNode; note?: ReactNode; mark?: boolean }) {
  return (
    <div className="flex items-center gap-2 py-1" style={{ paddingLeft: level * 22 }}>
      <Icon size={16} className={Icon === Folder || Icon === FolderOpen ? "shrink-0 text-warn" : Icon === FileSpreadsheet ? "shrink-0 text-ok" : "shrink-0 text-muted"} />
      <span className={mark ? "rounded bg-blueprint-soft px-1.5 font-semibold" : ""}>{children}</span>
      {note && <span className="text-[12px] text-muted">{note}</span>}
    </div>
  );
}

// ============================================================================ telas
function Overview() {
  return (
    <div className="space-y-5">
      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-line p-4">
          <p className="mb-3 flex items-center gap-2 font-semibold"><FileSpreadsheet size={17} className="text-ok" /> chamados.xlsx</p>
          <Sheet header={["Chamado", "Categoria", "Ponto"]} rows={[["SF-101", "Elétrica", "0418"], ["SF-102", "Hidráulica", "0731"]]} mark={[0]} />
        </div>
        <div className="rounded-xl border border-line p-4">
          <p className="mb-2 flex items-center gap-2 font-semibold"><FolderOpen size={17} className="text-warn" /> lote-setembro</p>
          <Line level={1} icon={Folder} mark note="orçamento e fotos">SF-101</Line>
          <Line level={1} icon={Folder} mark note="orçamento e fotos">SF-102</Line>
        </div>
      </div>
      <div>
        <p className="mb-2 font-semibold">Na tela, são quatro passos</p>
        <ol className="list-decimal space-y-1.5 pl-5">
          <li><b>Arquivos:</b> escolha a planilha e a pasta do lote.</li>
          <li><b>De-para das colunas:</b> confirme de onde vem cada campo.</li>
          <li><b>Conferência:</b> veja o que está certo e o que falta, linha a linha.</li>
          <li><b>Lote cadastrado:</b> pronto para executar.</li>
        </ol>
      </div>
    </div>
  );
}

const FIELDS: [string, string, string][] = [
  ["Esteira", "SETA ou SISR", "Pode ser a mesma para todos"],
  ["Categoria e sintoma", "Elétrica · Falha elétrica", "Como estão no cadastro (próxima tela)"],
  ["Descrição do problema", "Tomadas queimadas no caixa", "Como quem abriu o chamado escreveu"],
  ["Agência", "0418 ou Ag. Centro", "Número do ponto, nome ou os dois"],
  ["Onde estão os arquivos", "SF-101", "Pasta do chamado ou caminho do orçamento"],
];
const EXTRA: [string, string, string][] = [
  ["Data de abertura", "15/09/2026", "Define a ordem do backtest"],
  ["Data de encerramento", "05/10/2026", "Diz se o chamado ainda estava aberto em cada data"],
  ["Decisão real", "Aprovar, Aprovar com ressalvas, Devolver ou Análise detalhada", "É com ela que o resultado é comparado"],
];

function DataModel() {
  const table = (title: string, rows: [string, string, string][]) => (
    <>
      <tr className="border-t border-line bg-paper"><th colSpan={3} className="px-3 py-1.5 text-left font-semibold">{title}</th></tr>
      {rows.map(([f, e, h]) => (
        <tr key={f} className="border-t border-line/70 align-top">
          <td className="px-3 py-1.5 font-medium">{f}</td><td className="px-3 py-1.5">{e}</td><td className="px-3 py-1.5 text-muted">{h}</td>
        </tr>
      ))}
    </>
  );
  return (
    <div className="space-y-4">
      <Sheet header={["Chamado", "Esteira", "Categoria", "Sintoma", "Descrição", "Ponto", "Abertura"]}
        rows={[["SF-101", "SETA", "Elétrica", "Falha elétrica", "Tomadas queimadas…", "0418", "15/09/2026"], ["SF-102", "SETA", "Hidráulica", "Vazamento", "Pia da copa pingando…", "0731", "22/09/2026"]]} />
      <div className="overflow-x-auto rounded-lg border border-line">
        <table className="w-full min-w-[520px] text-[13px]">
          <thead><tr className="text-left text-muted"><th className="px-3 py-1.5 font-medium">Campo</th><th className="px-3 py-1.5 font-medium">Exemplo</th><th className="px-3 py-1.5 font-medium">Dica</th></tr></thead>
          <tbody>{table("Obrigatórios", FIELDS)}{table("Recomendados para o backtest", EXTRA)}</tbody>
        </table>
      </div>
      <a href="/api/imports/template" download="modelo_lote_chamados_atest.xlsx" className={link}><FileSpreadsheet size={15} /> Baixar o modelo da planilha</a>
    </div>
  );
}

function Accepted({ config }: { config: AppSettings }) {
  const [workstream, setWorkstream] = useState("SETA");
  const inFlow = (o: Option) => active(o) && (!o.workstreams?.length || o.workstreams.includes(workstream as never));
  const categories = config.categories.filter(inFlow);
  const [picked, setPicked] = useState("");
  const category = categories.find((c) => c.value === picked) ?? categories[0];
  const symptoms = config.symptoms.filter((s) => active(s) && (!s.categories?.length || (category && s.categories.includes(category.value))));
  const locations = (config.locations ?? []).filter(inFlow);
  const list = (items: Option[]) => (
    <ul className="grid gap-x-6 gap-y-1 sm:grid-cols-2">{items.map((o) => <li key={o.value} className="border-b border-line/60 py-1">{o.label}</li>)}</ul>
  );
  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2">
        <label><span className="mb-1 block font-medium">Esteira</span>
          <select value={workstream} onChange={(e) => setWorkstream(e.target.value)} className={control}><option>SETA</option><option>SISR</option></select>
        </label>
        <label><span className="mb-1 block font-medium">Categoria ({categories.length} nesta esteira)</span>
          <select value={category?.value ?? ""} onChange={(e) => setPicked(e.target.value)} className={control}>
            {categories.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
          </select>
        </label>
      </div>
      <section><h3 className="mb-1.5 font-semibold">Sintomas que valem para {category?.label ?? "a categoria"}</h3>{list(symptoms)}</section>
      {locations.length > 0 && <section><h3 className="mb-1.5 font-semibold">Locais da esteira {workstream} <span className="font-normal text-muted">(opcional)</span></h3>{list(locations)}</section>}
      <p className="text-muted">As mesmas listas estão na aba Listas do modelo da planilha.</p>
    </div>
  );
}

function Folders() {
  const [way, setWay] = useState<"number" | "path">("number");
  const byNumber = way === "number";
  return (
    <div className="space-y-4">
      <div role="group" aria-label="Como a planilha indica os arquivos" className="flex w-fit rounded-lg bg-paper p-0.5">
        {([["number", "Pasta com o número do chamado"], ["path", "Caminho escrito na planilha"]] as const).map(([v, l]) => (
          <button key={v} type="button" aria-pressed={way === v} onClick={() => setWay(v)} className={`rounded-md px-3 py-1.5 ${way === v ? "bg-sheet font-semibold shadow-sm" : "text-muted hover:text-ink"}`}>{l}</button>
        ))}
      </div>
      <div className="grid gap-4 md:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
        <div className="rounded-xl border border-line p-4">
          <Line icon={FolderOpen} note="← escolha esta pasta na tela">lote-setembro</Line>
          <Line level={1} icon={FolderOpen} mark>SF-101</Line>
          <Line level={2} icon={FileSpreadsheet} mark={!byNumber} note="só um Excel">orcamento.xlsx</Line>
          <Line level={2} icon={ImageIcon}>antes-1.jpg</Line>
          <Line level={2} icon={ImageIcon}>depois-1.jpg</Line>
          <Line level={2} icon={FileText}>relatorio.pdf</Line>
          <Line level={1} icon={Folder} mark>SF-102</Line>
        </div>
        <div className="space-y-3">
          {byNumber
            ? <Sheet header={["Chamado", "Categoria"]} rows={[["SF-101", "Elétrica"], ["SF-102", "Hidráulica"]]} mark={[0]} />
            : <Sheet header={["planilha_orcamento", "pasta_anexos"]} rows={[["SF-101/orcamento.xlsx", "SF-101"], ["SF-102/orcamento.xlsx", "SF-102"]]} mark={[0, 1]} />}
          <p>{byNumber
            ? <>É o jeito mais simples. No de-para, escolha a coluna do número do chamado também em <b>Pasta de anexos</b>.</>
            : <>Use quando o nome da pasta não é o número do chamado. O caminho parte da pasta do lote.</>}</p>
        </div>
      </div>
      <ul className="space-y-1.5">
        <li className="flex gap-2"><CircleCheck size={16} className="mt-0.5 shrink-0 text-ok" /> Fotos em JPG, PNG ou WEBP e documentos em PDF. Se tiver fotos, mande as do antes e do depois. Sem fotos, o chamado também entra.</li>
        <li className="flex gap-2"><CircleX size={16} className="mt-0.5 shrink-0 text-bad" /> Não crie outra pasta dentro da pasta do chamado (como “fotos”): o que estiver nela não entra.</li>
        <li className="flex gap-2"><CircleX size={16} className="mt-0.5 shrink-0 text-bad" /> Fotos em HEIC, do iPhone, não são aceitas. Converta para JPG.</li>
      </ul>
    </div>
  );
}

function Quote() {
  return (
    <div className="space-y-4">
      <Sheet header={["Descrição", "Unidade", "LPU", "Quantidade", "Valor unitário"]}
        rows={[["Visita técnica", "vb", "Sim", 1, "150,00"], ["Tomada 2P+T 20 A", "un", "Sim", 4, "38,00"], ["Suporte sob medida", "un", "Não", 1, "90,00"]]} />
      <ul className="list-disc space-y-1.5 pl-5">
        <li><b>Descrição</b>, <b>Quantidade</b> e o valor (unitário ou total) precisam estar preenchidos.</li>
        <li><b>LPU:</b> Sim se o item está na tabela de preços e Não se é fora dela. Em branco conta como Sim.</li>
        <li>O arquivo precisa ser Excel (.xlsx). Orçamento em PDF não serve como planilha.</li>
      </ul>
      <a href="/api/spreadsheet-template" download="modelo_orcamento_atest.xlsx" className={link}><FileSpreadsheet size={15} /> Baixar o modelo do orçamento</a>
    </div>
  );
}

function Mapping() {
  const rows: [string, string, ReactNode][] = [
    ["Categoria", "Tipo de serviço", <span key="a" className="flex items-center gap-1 text-ok"><CircleCheck size={14} /> 40 de 40 preenchidos</span>],
    ["Data de abertura", "Aberto em", <span key="b" className="flex items-center gap-1 text-bad"><CircleX size={14} /> 1 valor inválido: linha 5, “ontem”</span>],
    ["Esteira", "Mesmo valor para todos… SETA", <span key="c" className="flex items-center gap-1 text-ok"><CircleCheck size={14} /> 40 de 40 preenchidos</span>],
    ["Pasta de anexos", "Nº Chamado", <span key="d" className="flex items-center gap-1 text-ok"><CircleCheck size={14} /> 40 de 40 preenchidos</span>],
  ];
  return (
    <div className="space-y-4">
      <div className="overflow-x-auto rounded-lg border border-line">
        <table className="w-full min-w-[520px] text-[13px]">
          <thead className="bg-paper text-left text-muted"><tr><th className="px-3 py-2 font-medium">Campo do Atest.AI</th><th className="px-3 py-2 font-medium">Coluna da sua planilha</th><th className="px-3 py-2 font-medium">Conferência</th></tr></thead>
          <tbody>{rows.map(([f, c, k]) => (
            <tr key={f} className="border-t border-line/70"><td className="px-3 py-2 font-medium">{f}</td><td className="px-3 py-2"><span className="rounded-md border border-line px-2 py-1">{c}</span></td><td className="px-3 py-2">{k}</td></tr>
          ))}</tbody>
        </table>
      </div>
      <ul className="list-disc space-y-1.5 pl-5">
        <li>Sua planilha não tem a coluna? Em campos como Esteira, escolha <b>Mesmo valor para todos</b>.</li>
        <li>As colunas saíram estranhas? Ajuste a <b>Aba</b> e a <b>Linha do cabeçalho</b>, no alto da tela.</li>
        <li>O botão <b>Conferir os dados</b> só libera quando não falta nenhum campo obrigatório.</li>
      </ul>
    </div>
  );
}

const PROBLEMS: [string, string][] = [
  ["categoria 'Pintura' não cadastrada na esteira SETA", "Troque pelo nome do cadastro. A tela 3 deste tutorial mostra a lista."],
  ["data 'ontem' inválida: use dd/mm/aaaa", "Escreva a data completa, como 15/09/2026."],
  ["número do ponto '99999' inválido", "Use o número da agência, de 0 a 9999."],
  ["Pasta 'SF-103' não encontrada", "Confira se a subpasta existe e se o nome é igual ao da planilha."],
  ["a pasta de anexos tem 2 planilhas", "Deixe só o Excel do orçamento ou escreva o caminho dele na planilha."],
];

function Problems() {
  return (
    <div className="space-y-4">
      <div className="overflow-x-auto rounded-lg border border-line">
        <table className="w-full min-w-[520px] text-[13px]">
          <thead className="bg-paper text-left text-muted"><tr><th className="w-1/2 px-3 py-2 font-medium">Se aparecer</th><th className="px-3 py-2 font-medium">Faça isto</th></tr></thead>
          <tbody>
            {PROBLEMS.map(([e, f]) => (
              <tr key={e} className="border-t border-line/70 align-top"><td className="px-3 py-2 text-bad"><span className="flex gap-1.5"><CircleX size={14} className="mt-0.5 shrink-0" /> {e}</span></td><td className="px-3 py-2">{f}</td></tr>
            ))}
            <tr className="border-t border-line/70 align-top"><td className="px-3 py-2 text-warn"><span className="flex gap-1.5"><AlertTriangle size={14} className="mt-0.5 shrink-0" /> sem fotos</span></td><td className="px-3 py-2">A linha entra. A análise faz todas as conferências que não dependem de imagem e a nota de Fotos fica fora do score.</td></tr>
            <tr className="border-t border-line/70 align-top"><td className="px-3 py-2 text-warn"><span className="flex gap-1.5"><AlertTriangle size={14} className="mt-0.5 shrink-0" /> do cadastro anterior</span></td><td className="px-3 py-2">A categoria ou o sintoma é de uma base anterior. A linha entra assim mesmo, para você conferir chamados antigos.</td></tr>
          </tbody>
        </table>
      </div>
      <p>Para corrigir, ajuste a planilha ou a pasta no seu computador, volte com <b>Voltar ao de-para</b> e <b>Trocar os arquivos</b> e escolha de novo o que mudou.</p>
    </div>
  );
}

function Finish() {
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-blueprint-soft/50 px-4 py-3">
        <div><p className="font-semibold">Lote setembro</p><p className="text-[12px] text-ok">cadastrado agora, pronto para executar</p></div>
        <span className="text-muted">40 chamados · 01/09/2026 a 30/09/2026</span>
        <span aria-hidden className="inline-flex items-center gap-1.5 rounded-md bg-blueprint px-3 py-1.5 font-semibold text-white"><Play size={14} /> Executar lote</span>
      </div>
      <ul className="list-disc space-y-1.5 pl-5">
        <li>O lote aparece em <b>Validação › Backtest › Lotes cadastrados</b>.</li>
        <li>Antes de executar, escolha o modelo em <b>Configurações do backtest</b>. A análise usa o modelo por API e tem custo.</li>
        <li>No fim, o relatório compara o resultado com a <b>decisão real</b> da sua planilha.</li>
      </ul>
      <div className="rounded-xl border border-line p-4">
        <p className="mb-2 font-semibold">Antes de começar, confira</p>
        <ul className="space-y-1.5">
          {["Uma linha por chamado na planilha", "Categorias e sintomas com o nome do cadastro", "Datas no formato dd/mm/aaaa", "Uma subpasta por chamado, com um Excel de orçamento e, se houver, as fotos"].map((t) => (
            <li key={t} className="flex gap-2"><CircleCheck size={16} className="mt-0.5 shrink-0 text-ok" /> {t}</li>
          ))}
        </ul>
      </div>
    </div>
  );
}
