# Diplomová práca – Intradenná dynamika ceny Bitcoinu

## Dáta

Sviečky BTC/USDT z Binance (verejné dáta, bez API kľúča):

```bash
pip install -r requirements.txt
python src/download_binance.py --interval 1h --start 2018-01
python src/download_binance.py --interval 5m --start 2018-01
```

Výstup ide do `data/raw/` (necommituje sa). Časy sú v UTC.
Skript sťahuje mesačné ZIP súbory z data.binance.vision a aktuálny mesiac
doťahuje cez REST API (`api.binance.com/api/v3/klines`). Na konci vypíše
počet sviečok a chýbajúce úseky (napr. výpadky burzy).
