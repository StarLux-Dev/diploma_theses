# Diplomová práca: Intradenná dynamika ceny Bitcoinu

Kód k diplomovej práci „Intradenní dynamika ceny Bitcoinu pomocí modelů časových řad“ (N-EMOS, PEF MENDELU).

## Štruktúra
- `src/` skripty na stiahnutie a spracovanie dát
- `data/raw/` surové dáta (necommitujú sa, vytvoria sa skriptom)
- `data/processed/` spracované dáta
- `notebooks/` exploratívna analýza
- `R/` modely GARCH (rugarch)

## Stiahnutie dát z Binance
Nepotrebuješ API kľúč, endpoint je verejný.

```
pip install -r requirements.txt
python src/download_binance.py --interval 1h --start 2018-01-01 --end 2027-01-01
python src/download_binance.py --interval 5m --start 2018-01-01 --end 2027-01-01
```

Hodinové dáta: asi 79 tisíc sviečok, približne 80 požiadaviek, do minúty.
5-minútové dáta: asi 950 tisíc sviečok, približne 950 požiadaviek, okolo 5 minút.
Skript na konci vypíše medzery v dátach (výpadky burzy), ktoré treba popísať v práci.
