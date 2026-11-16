# Données du projet Eval-IoT

Les scénarios et les failles sont adaptés du benchmark LANCE, en version réduite. Les exécutions, détections et preuves sont simulées, et les tarifs sont indicatifs.

## Format

- Fichiers CSV en UTF-8, séparés par des virgules, avec une ligne d'en-tête.
- Une case vide correspond à NULL.
- Dates au format `AAAA-MM-JJ HH:MM:SS`.
- Tarifs en prix par million de tokens.

## Codes

Chaque ligne a un code (`M1`, `S2`, `O4`…), et les fichiers se référencent par ces codes. À l'import, ils servent à retrouver les clés étrangères.

## Ordre d'import

1. `modeles.csv`, `benchmarks.csv`, `scenarios.csv`
2. `benchmark_scenario.csv`, `vulnerabilites.csv`
3. `occurrences_attendues.csv`
4. `executions.csv`
5. `detections.csv`
6. `preuves.csv`

## À savoir

- `detections.csv` : `code_occurrence` vide = la détection ne correspond à aucune occurrence attendue.
- Une exécution en cours n'a ni date de fin ni tokens. Une exécution échouée n'a pas de date de fin.
