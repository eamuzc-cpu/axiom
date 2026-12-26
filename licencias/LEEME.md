# Código y modelos de terceros en AXIOM

| De dónde | Licencia | Qué tomó AXIOM |
|---|---|---|
| [OpenUltron](https://github.com/codeWithNitish01/OpenUltron) (derivado de OpenJarvis) | Apache 2.0 (`OpenUltron-Apache-2.0.txt`, `OpenUltron-NOTICE.txt`) | `axiom/voz/huella.py` (adaptado de `voice_id.py`: rutas, frases en español, umbral y descarga con checksum) y los patrones de `axiom/inyeccion.py` (de `security/injection_scanner.py`, con versiones en español) |
| [opensky](https://github.com/saadkamal/opensky) | MIT (`opensky-MIT.txt`) | `axiom/costo.py` (de `controls/cost.js`), la idea de los guardias de clic, «muestra números» y el zoom de `ubicar` |
| [ultron-assistant](https://github.com/Shae1234567/ultron-assistant) | MIT (`ultron-assistant-MIT.txt`) | `axiom/enlaces.py` (de `grounding.ts`), `axiom/pasajes.py` (idea de `passages.ts`), respaldo antes de sobrescribir |
| [Ultron de AbuZar](https://github.com/AbuZar-Ansarii/Ultron) | sin licencia | solo la idea de «deshacer» (`axiom/deshacer.py` es código propio) |
| Modelo WeSpeaker ResNet34 (VoxCeleb) | CC BY 4.0 | se descarga a `data/voz_id/` al decir «aprende mi voz» |
