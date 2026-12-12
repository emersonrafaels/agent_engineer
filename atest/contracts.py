"""Atalho para os contratos: regras e etapa em `atest.application.stages.contracts`, armazenamento em arquivo e
leitura do PDF em `atest.adapters.outbound.contracts_fs`. Mantido para os imports antigos."""

from atest.adapters.outbound.contracts_fs import ContractStore, extract_contract, pdf_pages  # noqa: F401
from atest.application.stages.contracts import *  # noqa: F403
from atest.application.stages.contracts import (  # noqa: F401
    CONTRACT_KINDS,
    Contract,
    ContractError,
    ContractPrice,
    ContractStage,
    Coverage,
    extract_contract_from_pages,
    in_force,
    same_supplier,
    slug,
    source,
)
