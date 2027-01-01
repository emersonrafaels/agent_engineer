import { useEffect, useState } from "react";
import { api, type Dataset, type QualityConfig } from "../../api";
import { InfoBox } from "../ui/InfoBox";
import { Card, NumberField, numText, Row, selectClass } from "./SettingRow";

type Key<G extends keyof QualityConfig> = Extract<keyof QualityConfig[G], string>;

/** Configuração › Qualidade e acesso: o portão da Validação e as regras de login deste portal. */
export function QualityEditor({ data, base, onChange }: { data: QualityConfig; base: QualityConfig; onChange: (d: QualityConfig) => void }) {
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  useEffect(() => { api.datasets().then(setDatasets).catch(() => undefined); }, []);
  const v = data.validation;
  const set = (group: keyof QualityConfig, patch: object) => onChange({ ...data, [group]: { ...data[group], ...patch } });
  /** `scale` 100 mostra a fração como porcentagem. */
  const number = <G extends keyof QualityConfig>(group: G, key: Key<G>, label: string, hint: string, unit: string, min: number, max: number, o: { scale?: number; integer?: boolean } = {}) => {
    const scale = o.scale ?? 1;
    const shown = (x: unknown) => Math.round(Number(x) * scale * 100) / 100;
    const now = data[group][key];
    const file = base[group][key];
    return (
      <Row key={key} label={label} hint={hint} changed={now !== file} fileValue={`${numText(shown(file))} ${unit}`}>
        <NumberField value={shown(now)} onChange={(x) => x !== null && set(group, { [key]: scale === 1 ? x : Math.round(x * 100) / (100 * scale) })} label={label} unit={unit} min={min} max={max} integer={o.integer} changed={now !== file} />
      </Row>
    );
  };
  const names = [...new Set([...datasets.map((d) => d.name), v.dataset])];
  return (
    <div className="space-y-5">
      <InfoBox id="admin-quality" title="O que é o portão de qualidade">
        Uma rodada da Validação abaixo destes mínimos <b>reprova a versão</b> do produto, antes de publicar modelo, prompt ou régua nova. Afrouxar os limites não melhora a análise: só deixa passar mais erros.
      </InfoBox>
      <Card title="Portão da Validação">
        <Row label="Conjunto avaliado" hint="Chamados com gabarito usados na rodada." changed={v.dataset !== base.validation.dataset} fileValue={base.validation.dataset}>
          <select value={v.dataset} onChange={(e) => set("validation", { dataset: e.target.value })} className={selectClass(v.dataset !== base.validation.dataset)} aria-label="Conjunto avaliado">
            {names.map((n) => <option key={n} value={n}>{datasets.find((d) => d.name === n)?.label.split(" (")[0] ?? n}</option>)}
          </select>
        </Row>
        {number("validation", "accuracy_min", "Acurácia mínima", "Recomendações iguais ao gabarito.", "%", 0, 100, { scale: 100 })}
        {number("validation", "kappa_min", "Kappa mínimo", "Concordância com o gabarito descontando o acaso (1 = total).", "", 0, 1)}
        {number("validation", "finding_f1_min", "F1 mínimo dos apontamentos", "Equilíbrio entre achar os problemas e não acusar à toa.", "%", 0, 100, { scale: 100 })}
        {number("validation", "score_error_max", "Erro máximo do score", "Diferença média, em pontos, entre o score e o do gabarito.", "pts", 0, 100)}
        {number("validation", "bootstrap_samples", "Amostras do intervalo de confiança", "Mais amostras dão um intervalo mais estável e demoram mais.", "", 100, 100000, { integer: true })}
      </Card>
      <Card title="Acesso a este portal" sub="Usuários e senhas ficam em Usuários e senha.">
        {number("admin", "session_hours", "Duração da sessão", "Depois disso é preciso entrar de novo. Vale a partir do próximo login.", "h", 0.25, 168)}
        {number("admin", "max_failed_logins", "Tentativas antes do bloqueio", "Senhas erradas seguidas para o mesmo usuário.", "", 1, 100, { integer: true })}
        {number("admin", "lockout_minutes", "Tempo de bloqueio", "Quanto o usuário espera para tentar de novo.", "min", 1, 1440, { integer: true })}
      </Card>
    </div>
  );
}
