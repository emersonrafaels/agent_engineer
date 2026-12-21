import { BookOpenCheck, ChevronDown, FileCode2, FileJson, Globe } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { viewerExportUrl } from "../api";
import { Tooltip } from "./ui/Tooltip";

/**
 * Exportar a versão de leitura: um único arquivo com os pareceres (o último de cada chamado, ou todas as versões) e as
 * fotos embutidas, para compartilhar com quem não tem o painel. O .aspx sobe no SharePoint como página; o .json abre
 * numa página já publicada, pelo botão "Abrir resultados". Detalhes em viewer/README.md.
 */
export function ViewerExport() {
  const [open, setOpen] = useState(false);
  const [allVersions, setAllVersions] = useState(false);
  const [photos, setPhotos] = useState(true);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !root.current?.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", close);
    return () => { window.removeEventListener("mousedown", close); window.removeEventListener("keydown", close); };
  }, [open]);

  const opts = { allVersions, photos };
  const item = "flex w-full items-start gap-2.5 rounded-md px-3 py-2 text-left hover:bg-paper";
  return (
    <div ref={root} className="relative">
      <Tooltip side="bottom" content="Gera uma página única, só de leitura, com os pareceres e as fotos, para compartilhar com as pessoas analistas">
        <button onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="menu"
          className={`flex items-center gap-1.5 rounded-lg border px-3 py-1.5 font-medium transition-colors ${open ? "border-blueprint bg-blueprint-soft text-blueprint" : "border-line bg-sheet hover:bg-paper"}`}>
          <BookOpenCheck size={14} /> Exportar versão de leitura <ChevronDown size={14} />
        </button>
      </Tooltip>
      {open && (
        <div role="menu" className="surgir absolute right-0 z-40 mt-2 w-80 rounded-xl border border-line bg-sheet p-1.5 text-sm shadow-xl">
          <a role="menuitem" href={viewerExportUrl("aspx", opts)} download onClick={() => setOpen(false)} className={item}>
            <Globe size={16} className="mt-0.5 shrink-0 text-blueprint" />
            <span><b className="block font-medium">Página para o SharePoint (.aspx)</b><span className="text-[12px] text-muted">Suba na biblioteca de documentos e compartilhe o link</span></span>
          </a>
          <a role="menuitem" href={viewerExportUrl("html", opts)} download onClick={() => setOpen(false)} className={item}>
            <FileCode2 size={16} className="mt-0.5 shrink-0 text-blueprint" />
            <span><b className="block font-medium">Página HTML</b><span className="text-[12px] text-muted">Abre direto no navegador, sem servidor</span></span>
          </a>
          <a role="menuitem" href={viewerExportUrl("json", opts)} download onClick={() => setOpen(false)} className={item}>
            <FileJson size={16} className="mt-0.5 shrink-0 text-blueprint" />
            <span><b className="block font-medium">Só os dados (.json)</b><span className="text-[12px] text-muted">Atualiza uma página já publicada pelo botão “Abrir resultados”</span></span>
          </a>
          <div className="mt-1 space-y-1.5 border-t border-line px-3 pb-1 pt-2 text-[13px]">
            <label className="flex items-center gap-2"><input type="checkbox" checked={allVersions} onChange={(e) => setAllVersions(e.target.checked)} /> Todas as versões de cada chamado</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={photos} onChange={(e) => setPhotos(e.target.checked)} /> Incluir as fotos (arquivo maior)</label>
            <p className="text-[11px] text-muted">Sem marcar, vai o último parecer de cada chamado analisado. Pode levar alguns segundos.</p>
          </div>
        </div>
      )}
    </div>
  );
}
