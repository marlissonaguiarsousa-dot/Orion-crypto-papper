# ORION Crypto Paper v1

Versão inicial de adaptação do ORION para o mercado cripto da Binance.

## Segurança
- Somente consulta dados públicos de candles (endpoint público de mercado).
- Não pede API Key nem Secret.
- Não envia ordens e não movimenta dinheiro.
- Spot simulado: apenas posições compradas; sem short e sem alavancagem.
- Os R$ 25 do usuário não são depositados nem usados pelo programa.

## O que faz
- Busca candles públicos BTCUSDT / ETHUSDT / BNBUSDT.
- Calcula EMA 20/50, RSI, ATR e volume médio.
- Simula entradas no fechamento do candle que confirma o sinal, com taxas e slippage estimados (sem usar preço de abertura passado).
- Aplica stop, alvo, limite diário e risco por operação.
- O limite diário considera o patrimônio marcado a mercado (incluindo posição aberta), não apenas o saldo livre.
- O candle ainda em formação é excluído do histórico para evitar sinais com dados incompletos.

## Limitações
- A estratégia ainda é baseada em regras/indicadores, não em IA treinada.
- Taxas e slippage são aproximações; ajustar conforme a conta e o nível VIP.
- Backtest simplificado: não garante execução real nos preços mostrados.
- A versão atual é somente PAPER/Spot simulado. Não há integração de ordens reais, Futures, alavancagem ou promessa de rentabilidade.
- Com banca pequena, filtros de tamanho mínimo da ordem e taxas podem resultar em poucas ou nenhuma operação; não se deve aumentar o risco apenas para forçar entradas.
- Capital simulado de USDT pode ser ajustado na interface. Não representa saldo real.

## Executar
Requer Python 3.10+:
```bash
pip install -r requirements.txt
streamlit run app.py
```
