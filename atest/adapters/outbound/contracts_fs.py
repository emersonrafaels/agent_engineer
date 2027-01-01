"""Adaptador `ContractRepository`: contratos em arquivos versionados (JSON por versão + o PDF ao lado) e a leitura
do texto do PDF (pypdf) para a extração no admin."""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import threading
from datetime import date, datetime
from pathlib import Path

from atest.application.session import LlmSession
from atest.application.stages.contracts import (
    Contract,
    ContractError,
    digits,
    extract_contract_from_pages,
    in_force,
    same_supplier,
    slug,
)
from atest.domain import Supplier

# ============================================================================ armazenamento
# data/references/contratos/<chave>/
#     v001.json, v002.json …   uma versão por arquivo (rascunho ou publicada), versionadas no git
#     <sha256[:16]>.pdf        o PDF de onde a versão foi extraída
_PART = r"[a-z0-9][a-z0-9-]{0,80}"
_KEY = re.compile(rf"^{_PART}/{_PART}$")  # "<empresa>/<data>": a pasta da empresa e, dentro dela, a do contrato
_VERSION = re.compile(r"^v(\d{3,})\.json$")



class ContractStore:
    """Contratos em arquivos versionados: uma pasta por empresa, dentro dela uma por contrato, com um JSON por versão
    e o PDF ao lado.

    Rascunho é editado no próprio arquivo; editar uma versão publicada cria o próximo vNNN como rascunho, e a anterior
    fica para os pareceres que a usaram. A chave é "<empresa>/<data>" e o id de uma versão é "<chave>.v<NNN>".
    """

    def __init__(self, root: Path):
        self.root = Path(root)
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ caminhos
    @staticmethod
    def _parse(cid: str) -> tuple[str, int]:
        key, _, n = cid.rpartition(".v")
        if not _KEY.match(key) or not n.isdigit():
            raise ContractError("Contrato não encontrado.", 404)
        return key, int(n)

    def _file(self, key: str, n: int) -> Path:
        return self.root / key / f"v{n:03d}.json"

    def _versions(self, key: str) -> list[int]:
        folder = self.root / key
        if not folder.is_dir():
            return []
        return sorted(int(m.group(1)) for p in folder.iterdir() if (m := _VERSION.match(p.name)))

    def _read(self, key: str, n: int) -> Contract:
        data = json.loads(self._file(key, n).read_text(encoding="utf-8"))
        return Contract.model_validate({**data, "id": f"{key}.v{n:03d}", "key": key})

    def _write(self, c: Contract, n: int) -> Contract:
        path = self._file(c.key, n)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(c.model_dump(mode="json", exclude={"id"}), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)  # gravação atômica: quem lê nunca vê o arquivo pela metade
        return self._read(c.key, n)

    # ------------------------------------------------------------------ PDF
    def pdf(self, sha: str) -> tuple[str, bytes] | None:
        """O PDF pelo sha256 (nome e conteúdo), procurando nas pastas dos contratos."""
        if not re.fullmatch(r"[0-9a-f]{16,64}", sha) or not self.root.is_dir():
            return None
        for path in self.root.glob(f"*/*/{sha[:16]}.pdf"):
            name = next((c.pdf_name for c in self.all() if c.pdf_sha == sha and c.pdf_name), path.name)
            return name, path.read_bytes()
        return None

    # ------------------------------------------------------------------ versões
    def get(self, cid: str) -> Contract:
        key, n = self._parse(cid)
        if not self._file(key, n).is_file():
            raise ContractError("Contrato não encontrado.", 404)
        return self._read(key, n)

    def all(self) -> list[Contract]:
        """Todas as versões, da mais nova para a mais antiga."""
        if not self.root.is_dir():
            return []
        keys = [f"{e.name}/{d.name}" for e in self.root.iterdir() if e.is_dir() for d in e.iterdir() if d.is_dir()]
        out = [self._read(key, n) for key in keys if _KEY.match(key) for n in self._versions(key)]
        return sorted(out, key=lambda c: (c.created_at or datetime.min, c.id), reverse=True)

    def create(self, c: Contract, author: str, pdf: tuple[bytes, str] | None = None) -> Contract:
        """Novo rascunho. Sem `key`, é um contrato novo: fica na pasta da empresa (nome do fornecedor; sem nome, o CNPJ),
        numa pasta com a data.

        Args:
            pdf: (conteúdo, nome do arquivo) do contrato, guardado na pasta dele.
        """
        with self._lock:
            key = c.key
            if not key:  # contrato novo: pasta própria, mesmo com dois envios do mesmo fornecedor no mesmo segundo
                company = slug(c.supplier_name) or digits(c.supplier_cnpj) or "sem-nome"
                base = f"{company}/{datetime.now():%Y%m%d-%H%M%S}"
                key, i = base, 1
                while (self.root / key).exists():
                    i += 1
                    key = f"{base}-{i}"
            update: dict = {"key": key, "status": "draft", "author": author, "created_at": datetime.now(), "published_at": None}
            if pdf is not None:
                content, name = pdf
                sha = hashlib.sha256(content).hexdigest()
                (self.root / key).mkdir(parents=True, exist_ok=True)
                (self.root / key / f"{sha[:16]}.pdf").write_bytes(content)
                update |= {"pdf_sha": sha, "pdf_name": name}
            n = (self._versions(key) or [0])[-1] + 1
            return self._write(c.model_copy(update=update), n)

    def save(self, cid: str, data: Contract, author: str) -> Contract:
        """Salva a edição. Rascunho é alterado no lugar; publicado vira o próximo vNNN como rascunho."""
        with self._lock:
            current = self.get(cid)
            update = {"key": current.key, "pdf_sha": data.pdf_sha or current.pdf_sha, "pdf_name": data.pdf_name or current.pdf_name}
            if current.status == "draft":
                keep = {"status": "draft", "author": author, "created_at": current.created_at, "published_at": None}
                draft = data.model_copy(update={**update, **keep})
                return self._write(draft, self._parse(cid)[1])
            return self.create(data.model_copy(update=update), author)

    def publish(self, cid: str, author: str) -> Contract:
        with self._lock:
            c = self.get(cid)
            if not c.supplier_name.strip() and not digits(c.supplier_cnpj):
                raise ContractError("Informe o nome ou o CNPJ do fornecedor antes de publicar.")
            if not c.categories:
                raise ContractError("Informe ao menos uma categoria (o produto do contrato) antes de publicar.")
            return self._write(c.model_copy(update={"status": "published", "author": author, "published_at": datetime.now()}), self._parse(cid)[1])

    def delete(self, cid: str) -> None:
        """Apaga um rascunho; sem versões na pasta, a pasta (e o PDF) também sai, e a da empresa, se ficar vazia."""
        with self._lock:
            c = self.get(cid)
            if c.status != "draft":
                raise ContractError("Só rascunhos podem ser apagados; a versão publicada fica para os pareceres que a usaram.")
            key, n = self._parse(cid)
            self._file(key, n).unlink()
            if not self._versions(key):
                shutil.rmtree(self.root / key, ignore_errors=True)
                company = (self.root / key).parent
                if company.is_dir() and not any(company.iterdir()):
                    company.rmdir()

    def find(self, supplier: Supplier, category: str, day: date) -> Contract | None:
        """Contrato publicado do fornecedor para a categoria, vigente no dia; de cada contrato vale a versão publicada mais nova."""
        latest: dict[str, Contract] = {}
        for c in self.all():  # da mais nova para a mais antiga
            if c.status == "published" and c.key not in latest:
                latest[c.key] = c
        found = [c for c in latest.values() if same_supplier(c, supplier) and category in c.categories and in_force(c, day)]
        return max(found, key=lambda c: c.published_at or datetime.min) if found else None


# ============================================================================ extração (admin)
def pdf_pages(content: bytes) -> list[str]:
    """Texto de cada página do PDF (vazio para página sem texto)."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(content))
        return [(p.extract_text() or "").strip() for p in reader.pages]
    except Exception as e:  # PDF corrompido ou protegido: a mensagem vai para a tela
        raise ContractError(f"Não foi possível ler o PDF: {e}") from e



def extract_contract(session: LlmSession, content: bytes, name: str) -> Contract:
    """Lê o PDF e pede ao modelo coberturas, preços, objeto e vigência (`extract_contract_from_pages`).

    Raises:
        ContractError: PDF ilegível ou sem texto (contrato escaneado precisa de outra via).
        ProviderError: erro do provedor.
    """
    return extract_contract_from_pages(session, pdf_pages(content), name)
