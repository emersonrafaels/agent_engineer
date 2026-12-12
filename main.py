"""Atest.AI — ponto de entrada.

Toda a configuração está em config/*.toml (Dynaconf). Rode:  python main.py
- execution.action = "panel"    → sobe o painel web
- execution.action = "batch"    → roda os chamados (síncrono ou Message Batches) e grava as saídas
- execution.action = "validate" → roda o conjunto de validação e aplica o portão de qualidade (código de saída 1 se reprovar)
Trocar de ambiente: ATEST_ENV=production python main.py
Trocar a porta do painel: python main.py --port 8080

Estilo Lambda (um chamado por evento, parecer em JSON; ver atest/handler.py):
- AWS Lambda: handler "main.lambda_handler"
- Local:      python main.py --ticket 00534519      (chamado da pasta de dados)
              python main.py --event evento.json    (evento completo; "-" lê da entrada padrão)
"""

from atest.adapters.inbound.cli import Application, lambda_handler, main  # noqa: F401  (main.lambda_handler na Lambda)

if __name__ == "__main__":
    main()
