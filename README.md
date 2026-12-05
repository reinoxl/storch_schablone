# Storch-Schablone / Stork Template

![Storch](images/stork_colored.png)

## Deutsch

Eine skalierbare Bastelvorlage für einen Storch, z. B. als Geburtsstorch für den Garten. Die fertigen PDFs in [pdf/A4/](pdf/A4/) gibt es von 60 cm bis 2 m Länge (in 20-cm-Schritten). Ausdrucken, zusammenkleben, auf Holz übertragen, aussägen und anmalen.

**Wichtig:** in Originalgröße drucken (100 %, nicht „An Seite anpassen“). Auf Seite 1 ist ein 10-cm-Prüfbalken.

Das Skript funktioniert mit fast jeder SVG-Datei, nicht nur mit dem Storch:

```bash
pip install -r requirements.txt
python scripts/svg_to_tiles.py svg/stork.svg --length 120 --paper A4   # A5 | A4 | A3 | A2
```

## English

A scalable template for a stork, e.g. a birth announcement stork for the garden. Ready-made PDFs in [pdf/A4/](pdf/A4/) go from 60 cm to 2 m length (20 cm steps). Print, tape together, trace onto wood, cut out and paint.

**Important:** print at actual size (100 %, not "fit to page"). Page 1 has a 10 cm test bar.

The script works with almost any SVG file, not just the stork:

```bash
pip install -r requirements.txt
python scripts/svg_to_tiles.py svg/stork.svg --length 120 --paper A4   # A5 | A4 | A3 | A2
```

Further options (overlap, margin, multiple sizes at once): `python scripts/svg_to_tiles.py -h`
