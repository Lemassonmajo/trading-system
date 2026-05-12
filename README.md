# Trading System

Day trading sistematizado para crypto y forex con análisis multi-capa, paper trading, backtest y loop de aprendizaje. Compatible con **Claude Code**, **Claude Desktop** y **Cursor**.

## Filosofía

- Solo paper trading hasta pasar el gate de promoción a real (ver `docs/architecture.md`).
- Skills atómicas, no monolito. Cada capa es independiente y testeable.
- Append-only journal. Postmortem cierra el loop. Sin postmortem no hay sistema.
- No es asesoramiento financiero. Esta es una herramienta personal de investigación y disciplina operativa.

## Skills

```
data-layer         → fetch OHLCV de Binance/OANDA + macro + sentiment
regime-detector    → volatilidad / tendencia / sesión
breakout-analyst   → setup primario de Fase 1
risk-manager       → position sizing, stops, daily limit
execution-paper    → Binance testnet + OANDA practice
backtest           → replay histórico con la misma ruta que en vivo
journal            → SQLite append-only con contexto completo
postmortem         → review diario/semanal + ajuste de pesos
orchestrator       → corre la pipeline cada 15m
```

## Instalación

### 1. Clonar e instalar dependencias

```bash
git clone <repo> trading-system
cd trading-system
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configurar credenciales

```bash
cp .env.example .env
# Editar .env con las claves de:
#   - Binance testnet (spot)
#   - OANDA practice
#   - FRED (gratis)
```

Crear cuentas:
- Binance testnet spot: https://testnet.binance.vision/
- OANDA practice: https://www.oanda.com/ → demo account → API
- FRED API key: https://fred.stlouisfed.org/docs/api/api_key.html

### 3. Bootstrap

```bash
python scripts/bootstrap.py
# Cuando esté todo OK:
python scripts/bootstrap.py --download-history
```

El bootstrap verifica todo (Python, paquetes, conectividad, DB) y opcionalmente descarga 30 días de histórico 15m para los 3 pares activos.

---

## Uso por cliente

### Claude Code

Si tienes Claude Code instalado:

```bash
# Desde fuera del repo, registra el directorio como plugin local
cd /donde/quieras
claude
> /plugin marketplace add /ruta/absoluta/al/trading-system
> /plugin install trading-system
```

A partir de aquí, en Claude Code dentro del repo, las 9 skills están disponibles por nombre. Ejemplo:

```
> analiza BTC con la skill breakout-analyst
> qué dice el journal de los últimos 7 días
> corre el bootstrap
```

### Cursor

Cursor lee `.cursor/rules/trading-system.mdc` automáticamente al abrir el repo. La regla referencia los SKILL.md por path. Para que Cursor las use:

```
1. Abrir el repo en Cursor
2. Cursor detecta .cursor/rules/trading-system.mdc al primer mensaje al agente
3. Pedir tareas en lenguaje natural — el agente leerá la skill correspondiente
```

Ejemplo en el chat de Cursor:

```
"Lee skills/data-layer/SKILL.md y descarga las últimas 500 velas 15m de BTCUSDT al DuckDB"
```

### Claude Desktop

Para Claude Desktop, lo más limpio es exponer las skills como un MCP server (Fase 5). Mientras tanto, puedes invocarlas como Python scripts directamente desde la terminal del MCP filesystem o adjuntando archivos al chat.

---

## Comandos clave

```bash
# Inicializar journal
python skills/journal/scripts/init_db.py

# Descargar 500 velas 15m de BTC
python skills/data-layer/scripts/binance_fetch.py \
  --pair BTCUSDT --interval 15m --limit 500 \
  --output shared/db/historical.duckdb

# Descargar 500 velas 15m de EUR/USD
python skills/data-layer/scripts/oanda_fetch.py \
  --pair EUR_USD --granularity M15 --count 500 \
  --output shared/db/historical.duckdb

# Fear & Greed Index
python skills/data-layer/scripts/sentiment_fetch.py --indicator fear_greed

# Position size de un signal hipotético
python skills/risk-manager/scripts/calculate.py size \
  --pair BTCUSDT --direction long \
  --entry 64520 --stop 64180 --target 64860 --equity 10000

# Logear una señal
python skills/journal/scripts/log_trade.py new \
  --pair BTCUSDT --setup breakout --direction long \
  --signal-ts "2026-05-11T10:00:00Z" \
  --entry-price 64520 --stop-price 64180 --target-price 64860 \
  --position-size 0.0772 --risk-pct 0.5 \
  --regime '{"volatility":"medium","trend":"up","session":"overlap_lon_ny"}' \
  --reasoning "Test signal" \
  --inputs '{"atr14":280,"rsi14":56,"vol_ratio":1.7}'

# Ver últimos 7 días
python skills/journal/scripts/query_history.py --since 7d
python skills/journal/scripts/query_history.py --since 30d --metrics
```

---

## Plan de fases

Ver `docs/architecture.md` para el plan completo. Resumen:

- **Fase 0** *(3-5 días)*: setup, data-layer, journal funcionando, histórico descargado. **← Listo con esta entrega**
- **Fase 1** *(5-7 días)*: regime-detector + breakout-analyst + risk-manager + backtest
- **Fase 2** *(1-2 semanas)*: execution-paper + orchestrator + paper trading en vivo
- **Fase 3** *(2 semanas)*: postmortem + weight adjustment
- **Gate a real**: profit factor > 1.3 / 4 semanas / drawdown < 5% / 40+ trades
- **Fase 4**: expansión a 7 pares + segundo analista
- **Fase 5**: MCP server para invocación nativa cross-cliente

## Aviso

Esta es una herramienta personal. Las señales generadas no son recomendaciones de inversión. El trading involucra riesgo de pérdida total del capital. El sistema está diseñado deliberadamente para **no** ejecutar trades reales hasta que se cumplan criterios objetivos de validación documentados en `shared/config/risk.yaml`.
