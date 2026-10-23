# Modelo de detección

## Estado

| | |
|---|---|
| Código | Repositorio separado `https://github.com/CristianRMD/VecindApp_detection` |
| Último commit | `92a55da` ("consolidacion de los tres modelos") |
| Copia de trabajo revisada (18-10-2026) | Tiene cambios **sin confirmar** de la "Revisión II" (17-10-2026): se retiraron el clasificador de violencia y la capa cinemática, y se añadieron el verificador CLIP, la perspectiva y la cobertura |
| En este repositorio | **No incorporado.** Solo existe el paquete reservado `src/vecindapp/inference/` |
| Licencia | **AGPL-3.0**, impuesta por Ultralytics (la declaran los propios pesos). Ver `AVISOS.md` del repositorio del modelo |

No hay ningún endpoint de detección. No se debe publicar uno que simule
resultados.

## Qué hace el modelo hoy

Es un **agente local** pensado para el mini PC del negocio. Analiza video
(`.mp4`; RTSP pendiente) con una cascada:

- `person_yolov8n.pt` cuenta personas;
- `person_yolov8n-pose.pt` sigue a las personas y obtiene los puntos clave de la postura;
- `weapon_yolov8s.pt` detecta armas;
- un verificador CLIP opcional (`open_clip_torch`) comprueba el arma.

Su CLI es `python analizar.py`. Por cada incidente escribe un JSON de evento
inmutable y un clip de 10 s antes y 5 s después. Su propio README marca como
pendiente la **Fase 4: RTSP, reconexión, envío a la API y exportación a ONNX**.

### Salida observada (referencia, no contrato)

Campos de un evento real generado el 18-10-2026:
`event_id`, `incident_id`, `event_kind` (`apertura`/`escalada`), `business_id`,
`camera_id`, `event_type`, `event_label`, `severity`, `notify`,
`notification_policy`, `delivery` (`no_implementado`), `evidence_score`
(**no es una probabilidad**), `evidence[]`, `detected_at`, `people_count`,
`threat_persons`, `evidence_url`, `run_id`, `config_hash`, `code_version`.

Esto describe lo que el modelo emite, **no** el contrato de la API de ingesta.
Ese contrato se debe acordar y documentar en [contratos.md](contratos.md).
Hay que tener en cuenta que:

- `evidence_url` es hoy una **ruta local relativa**. Debe convertirse en una
  referencia de almacenamiento persistente; ver [evidencias.md](evidencias.md).
- `notify` y `severity` son la política del modelo. No son una decisión de la
  autoridad; ver [reglas-producto.md](reglas-producto.md).

## Dependencias del modelo

Las declara `requirements.txt` del repositorio del modelo: `torch` y
`torchvision` (CPU, desde `https://download.pytorch.org/whl/cpu`),
`ultralytics>=8.3.0`, `opencv-python>=4.8.0`, `lap>=0.5.12`, `PyYAML>=6.0`,
`numpy>=1.24` y `open_clip_torch>=2.24` (opcional).

El 23-10-2026 se instalaron y se ejecutaron en este repositorio con
**Python 3.11**: torch 2.14.1+cpu, torchvision 0.29.1+cpu, ultralytics 8.4.184,
opencv-python 5.0.0.93, lap 0.5.13, numpy 2.4.6. El circuito completo
--endpoint, lectura desde Cloudinary, detección, subida del clip e inserción
en Supabase-- se verificó sobre esa versión.

> Una comprobación previa (18-10-2026) indicaba que las wheels resolvían
> también para 3.13. Resolver no es ejecutar: torch, opencv y ultralytics
> traen código compilado, y la inferencia **nunca se ha ejecutado en 3.13**.
> Por eso la versión oficial es 3.11.

## Artefactos (pesos)

- `models/person_yolov8n.pt`, `models/person_yolov8n-pose.pt` y
  `models/weapon_yolov8s.pt` suman unos 35 MB y se versionan en el
  repositorio del modelo.
- Los pesos de CLIP (~600 MB) se descargan la primera vez en `models/clip/`.
- En **este** repositorio los pesos **no se versionan** (`.gitignore` excluye
  `*.pt`, `*.pth`, `*.onnx` y `models/`). Al incorporar el modelo, documenta
  aquí de dónde se descargan (release, almacenamiento de artefactos), su
  huella SHA-256 y la variable de entorno que indica su ruta.

## Ejecución sin bloquear la API

Inferir un fotograma cuesta decenas o cientos de milisegundos de CPU por
modelo. Por eso:

- **Nunca** se infiere dentro de una ruta `async` ni en el hilo del bucle de
  eventos.
- `run_in_threadpool` no basta para video: ocupa los hilos que atienden
  solicitudes y compite por la CPU.
- El mecanismo adecuado es un **proceso trabajador separado**. La API
  registra la petición o el evento y responde (`202 Accepted` si procede); el
  trabajador infiere y publica el resultado. La cola o el canal entre ambos
  está **pendiente** y depende de dónde corra la inferencia (agente local o
  servidor; ver [decisiones.md](decisiones.md)).
- Los pesos se cargan de forma diferida, una sola vez por proceso trabajador.
  Nunca al importar módulos ni en pruebas que no los necesitan.

## Procedimiento de incorporación

1. El equipo decide la licencia (ver `AVISOS.md` del repositorio del modelo:
   AGPL, ONNX con `onnxruntime`, licencia comercial o detector permisivo).
2. El autor del modelo confirma y etiqueta la versión de referencia en su
   repositorio.
3. Se copia el código de inferencia en `src/vecindapp/inference/`, sin
   videos, eventos, resultados ni pesos. Se conserva la procedencia (commit de
   origen) en este documento.
4. Las dependencias del modelo van en un grupo opcional (`uv add --group model
   ...`), con el índice de PyTorch CPU declarado en `[tool.uv.sources]`. Así
   las pruebas de la API no instalan torch.
5. Imports diferidos: `import torch` y `ultralytics` dentro de las funciones
   que cargan el modelo.
6. Pruebas de entradas y salidas sin pesos. Las pruebas que necesitan pesos
   se marcan y se omiten de forma explícita si faltan.
7. Se actualizan este documento, el README y AGENTS.md.

La skill `.agents/skills/integracion-modelo/` detalla las comprobaciones.
