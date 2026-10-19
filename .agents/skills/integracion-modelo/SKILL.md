---
name: integracion-modelo
description: Incorporar, modificar o invocar el modelo de detección de VecindApp (YOLO de personas/pose/armas, verificador CLIP) en src/vecindapp/inference/, o validar sus entradas y salidas. Úsala para cualquier tarea que toque inferencia, pesos, eventos del modelo o sus dependencias (torch, ultralytics, opencv).
---

# Integración del modelo de detección

## Consulta primero

- `docs/modelo.md`: estado, licencia, dependencias, pesos, salida observada y
  procedimiento de incorporación.
- `docs/reglas-producto.md`: lo que el modelo **no** decide.
- `docs/evidencias.md`: tratamiento de los clips.

## Estado real

El código del modelo **no está** en este repositorio. Vive en
`CristianRMD/VecindApp_detection`. `src/vecindapp/inference/` solo contiene un
docstring. No hay comandos de inferencia en este repositorio. No ejecutes ni
documentes comandos que no existen aquí.

## Precondición para incorporarlo

1. Hay una decisión de licencia registrada en `docs/decisiones.md` (AGPL-3.0
   por Ultralytics u otra alternativa).
2. Hay un commit o una etiqueta de referencia confirmados en el repositorio del
   modelo. La copia de trabajo tenía cambios sin confirmar el 18-10-2026.

Si falta alguna, detente y pídela. No copies código AGPL sin esa decisión.

## Procedimiento

1. Copia solo el código de inferencia (`src/*.py`, la configuración
   necesaria) en `src/vecindapp/inference/`. Nunca videos, `eventos/`,
   `resultados/` ni pesos. Anota el commit de origen en `docs/modelo.md`.
2. Dependencias en un grupo opcional para que la API no las necesite:
   `uv add --group model ultralytics opencv-python lap PyYAML numpy`, más
   `torch` y `torchvision` desde el índice CPU de PyTorch declarado en
   `[tool.uv.sources]` / `[[tool.uv.index]]` con `explicit = true`. Comprueba
   con `uv lock` y `uv sync --locked --group model`.
3. Imports diferidos: `torch`, `ultralytics`, `cv2` y `open_clip` se importan
   dentro de las funciones que cargan o usan el modelo, nunca al nivel del
   módulo.
4. La ruta de los pesos entra por `Settings` (`VECINDAPP_...`); nunca rutas
   absolutas en el código. Documenta la descarga y la huella SHA-256.
5. Define con Pydantic la entrada (fuente de video, cámara, negocio) y la
   salida (evento). Valida la salida antes de que salga del módulo. Los campos
   observados están en `docs/modelo.md`; el contrato de ingesta se acuerda en
   `docs/contratos.md`.
6. Ejecución: proceso trabajador separado de la API (ver "Ejecución sin
   bloquear la API" en `docs/modelo.md`). Nunca en una ruta `async` ni en el
   pool de hilos de las solicitudes.

## Restricciones

- No inventes detecciones, métricas ni ejemplos de salida. Si necesitas un
  ejemplo, usa uno generado de verdad por el modelo y cita su `run_id`.
- No publiques endpoints que simulen una detección.
- `evidence_score` no es una probabilidad; no lo presentes como "% de atraco".
- `notify` y `severity` son la política del modelo, no la decisión de la autoridad.
- `evidence_url` es una ruta local; no la persistas como referencia definitiva.

## Pruebas

- Validación de esquemas y conversión de salidas sin pesos (rápidas, siempre
  se ejecutan).
- Una prueba que necesite pesos se marca (registra el marcador en
  `[tool.pytest.ini_options]`) y se omite con `pytest.skip` y un motivo
  explícito si faltan. Nunca se da por aprobada si no se ejecutó.
- Comprueba que `import vecindapp.main` no importa `torch`
  (`"torch" not in sys.modules`).

## Terminado cuando

- `uv run pytest` pasa sin el grupo `model` instalado.
- Las pruebas con pesos se ejecutaron, o se informa de forma explícita que no se ejecutaron.
- `docs/modelo.md`, el README y AGENTS.md reflejan el nuevo estado.
- La skill `verificacion-cambios` pasa completa.
