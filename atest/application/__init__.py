"""Camada de aplicação do hexágono: os casos de uso (análise de um chamado, lote, validação, backtest), as etapas
da análise e as portas (`ports`) por onde elas falam com o mundo de fora.

Aqui não entra infraestrutura: nada de arquivo, Excel, banco, HTTP ou SDK de provedor. Quem liga as portas aos
adaptadores (`atest.adapters`) é o `atest.bootstrap`.
"""
