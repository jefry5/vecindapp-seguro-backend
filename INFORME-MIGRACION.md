# Informe de migración del modelo de detección

**Fecha:** 23-10-2026
**Origen:** `CristianRMD/VecindApp_detection` (copia de trabajo local)
**Autor de la decisión:** Cristian Morales

Este documento existe porque la migración se hizo **omitiendo deliberadamente
las reglas de `AGENTS.md` y de las skills de `.agents/skills/`**, por decisión
expresa del autor del modelo. Aquí queda registrado qué se omitió, por qué y
qué habría que hacer para cumplirlo si el equipo lo decide.

---

## 1. Qué se migró

| origen | destino |
|---|---|
| `src/*.py` (10 módulos del motor) | `src/vecindapp/inference/` |
| `analizar.py` | `src/vecindapp/inference/analizar.py` |
| `src/publicar.py` | `src/vecindapp/integrations/publicar.py` |
| `api.py` | `src/vecindapp/api/ejecutar_modelo.py` (como `APIRouter`) |
| `config.yaml` | `config_modelo.yaml` (raíz) |
| `videos_cloudinary.json` | raíz |
| `supabase_tabla_eventos.sql` | raíz |
| `.env` | raíz (ignorado por git) |
| `models/*.pt` (3 ficheros, 35 MB) | `models/` |

**No se migró:** `benchmark.py`, `videos/` (1,2 GB), `eventos/`, `README.md`,
`MANUAL.txt`, `AVISOS.md`, `LICENSE`.

---

## 2. Reglas omitidas

### 2.1 Pesos del modelo versionados — **la omisión principal**

> `AGENTS.md:121` — *«No subas secretos, datos personales, imágenes, videos,
> datasets ni pesos.»*
> `verificacion-cambios:42` — *«ningún `.mp4`, imagen, dataset, `.pt`, `.pth`
> ni `.onnx`.»*
> `integracion-modelo:35` — *«Nunca videos, `eventos/`, `resultados/` ni pesos.»*

Los tres `.pt` (35 MB) están en `models/` y se versionan.

**Para cumplirla:** descomentar `models/` en `.gitignore`, publicar los pesos
en una descarga externa, documentar su huella SHA-256 y que la ruta entre por
`Settings`.

### 2.2 Licencia AGPL-3.0 sin registrar — **la de mayor riesgo**

> `integracion-modelo:30` — *«Hay una decisión de licencia registrada en
> `docs/decisiones.md` (AGPL-3.0 por Ultralytics u otra alternativa). […] No
> copies código AGPL sin esa decisión.»*

Los pesos de Ultralytics **declaran AGPL-3.0 en sus propios metadatos**. Este
repositorio **no tiene fichero `LICENSE`** y `docs/decisiones.md` no registra
ninguna decisión al respecto.

Distribuir el agente instalado en el equipo de un negocio constituye
distribución, y activa las obligaciones de la AGPL sobre el código enlazado.

**Para cumplirla:** registrar la decisión en `docs/decisiones.md`, añadir un
`LICENSE`, y copiar el contenido de `AVISOS.md` del repositorio del modelo,
que documenta la procedencia de cada peso.

### 2.3 Python 3.13 → 3.11  ·  RESUELTO el 23-10-2026

> `AGENTS.md` — *«Python 3.13»*

**Esto ya no es una omisión: es una decisión cambiada y registrada.** La
versión oficial del backend pasa a ser **Python 3.11**, siguiendo la receta
que el propio `docs/decisiones.md` documentaba para este caso.

El motivo no es comodidad. La decisión anterior se apoyaba en una
comprobación del 18-10-2026 de que las *wheels resolvían* para 3.13. Resolver
no es ejecutar: torch, opencv y ultralytics traen código compilado, y la
inferencia **nunca se ha ejecutado en 3.13**. En 3.11 sí: el circuito completo
se verificó el 23-10-2026.

Cambiado en `.python-version`, `requires-python`, `target-version` de Ruff,
`python_version` de mypy, `AGENTS.md`, `README.md`, `docs/decisiones.md` y
`docs/modelo.md`.

### 2.3b `uv` y el lockfile  ·  RESUELTO el 23-10-2026

> `AGENTS.md` — *«`uv add <paquete>`. Nunca `pip install`»* · *«Commit de
> `pyproject.toml` y `uv.lock` juntos»*

Durante la migración se usó `venv` y `pip` porque `uv` no estaba instalado, y
`pyproject.toml` se editó a mano, lo que dejó `uv.lock` desfasado.

Ya está corregido: `uv` instalado, `uv.lock` regenerado y `uv lock --check`
pasa. Al hacerlo apareció un fallo que el lockfile antiguo ocultaba:

**`torch` no estaba declarado**, sólo mencionado en un comentario. Como
`ultralytics` depende de él, `uv` lo habría resuelto desde PyPI, que en
Windows y Linux entrega la build **con CUDA**: ~2,5 GB en vez de ~200 MB, sin
ningún beneficio porque el modelo corre en CPU. Se declaró el índice CPU de
PyTorch en `[[tool.uv.index]]` con `explicit = true`.

**Queda pendiente** ejecutar `uv sync` para validar que el entorno que produce
el lockfile es equivalente al que se probó con `pip`. Las versiones fijadas
coinciden con las instaladas en los 11 paquetes críticos.

### 2.4 Dependencias de ML sin decisión registrada

> `AGENTS.md` — *«No añadas SDK de proveedores, ORM ni frameworks de ML sin una
> decisión registrada en `docs/decisiones.md`.»*

Añadidos sin registrar: `torch`, `torchvision`, `ultralytics`,
`opencv-python`, `lap`, `cloudinary`, `python-dotenv`.

También: `integracion-modelo:40` pide que las dependencias del modelo vayan en
**un grupo opcional** para que la API no las necesite. Están en las
dependencias principales, así que levantar la API arrastra 1,2 GB de entorno.

### 2.5 Imports diferidos

> `AGENTS.md:50` — *«`inference/` […] No carga pesos al importar.»*
> `integracion-modelo:43` — *«`torch`, `ultralytics`, `cv2` y `open_clip` se
> importan dentro de las funciones que cargan o usan el modelo, nunca al nivel
> del módulo.»*

Seis módulos importan `cv2`/`ultralytics` al nivel de módulo:
`analizar.py`, `det_armas.py`, `det_personas.py`, `evidencia.py`,
`fuente_video.py`, `hud.py`.

**Parcialmente respetado:** se comprobó que `create_app()` **no** carga `torch`
ni `cv2` (el router sólo lanza un subproceso). La propiedad que la regla
persigue se cumple; la técnica que prescribe, no.

**Falta la prueba** que exige la skill: que `import vecindapp.main` no deje
`torch` en `sys.modules`.

### 2.6 Configuración fuera de `Settings`

> `AGENTS.md` — *«Toda la configuración entra por `Settings`
> (`core/config.py`), con prefijo `VECINDAPP_`»* · *«Usa `SecretStr` para
> credenciales»*

- Los umbrales del modelo vienen de `config_modelo.yaml`, no de `Settings`.
- Las credenciales se leen con `os.environ` y sin prefijo: `CLOUDINARY_URL`,
  `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`.
- No se usa `SecretStr` en ningún sitio.
- Sólo `VECINDAPP_MAX_ANALISIS` sigue la convención.
- `.env.example` no documenta las variables nuevas.

### 2.7 Endpoint sin contrato

> `AGENTS.md` — *«Hoy **no hay** contratos ni modelado autorizados: no los
> inventes. Si la tarea los necesita, detente y pide la definición.»*
> `endpoints-api` — *«Documenta o confirma el contrato en `docs/contratos.md`.»*

`POST /ejecutar-modelo/video/{numero}`, `GET /videos` y `GET /ejecuciones` se
crearon sin contrato previo. `docs/contratos.md` sigue vacío.

Lo mismo con la persistencia: la tabla `eventos` se creó en Supabase sin pasar
por `docs/datos.md` ni registrar el motor en `docs/decisiones.md`.

### 2.8 Nombres de código en español

> `AGENTS.md` — *«Nombres de código en inglés; documentación y mensajes al
> usuario en español.»*

Todo el motor está en español: `det_armas`, `fusion`, `Cerebro`, `analizar`,
`publicar`, `FuenteVideo`, `DetectorArmas`. Son ~2300 líneas; renombrarlas
sería una refactorización mayor con riesgo de romper lo que ya está medido.

### 2.9 Calidad y pruebas

> `AGENTS.md` — *«`mypy --strict` debe pasar»* · *«Ruff decide el formato»*
> · *«Pruebas proporcionales al cambio»*
> `verificacion-cambios` — las cinco comprobaciones antes del commit

- **No se ejecutó** `ruff format`, `ruff check`, `mypy` ni `pytest`.
- El motor **no tiene tipado completo**; `mypy --strict` fallaría ampliamente.
- **No hay pruebas** para el router nuevo.
- `src/vecindapp/inference/fusion.py:45` usa un import relativo
  (`from .evento import …`) donde la regla pide absolutos desde `vecindapp`.

### 2.10 Evidencias

> `evidencias-almacenamiento` — *«El bucket es privado»* · *«Las URLs firmadas
> se generan al consultar, con caducidad corta»*

La carpeta `vecindapp/evidencias` de Cloudinary es **pública**: cualquiera con
la URL puede ver el clip. No hay firma ni caducidad. `clip_url` se guarda en
Supabase como referencia permanente, que la skill desaconseja explícitamente.

---

## 3. Lo que sí se respetó

No por seguir la regla, sino porque coincide con el buen diseño:

- **`create_app()` no carga `torch` ni `cv2`** — verificado.
- **Esquemas Pydantic** en el router; ninguna ruta devuelve `dict` suelto.
- **`publicar.py` en `integrations/`**, que es donde la arquitectura lo sitúa.
- **No se copiaron** videos, `eventos/` ni clips de evidencia.
- **El modelo corre en un proceso aparte**, nunca en el bucle de eventos.
- `.env` y `logs/` quedan ignorados por git.

---

## 4. Lo que hay que hablar con el equipo

**Los nombres de los campos no coinciden.** `docs/modelo.md` describe una
salida con `evidence_score`, `evidence[]`, `threat_persons`, `run_id`,
`config_hash`, `code_version`, `incident_id` y `event_kind`. El modelo emite
`confidence`, `detections`, `_atacantes`, y la tabla de Supabase usa `tipo`,
`senales` y `confianza` en español.

**`docs/modelo.md` describe una versión del detector que no es ésta.** Dice
haber revisado la copia de trabajo el 18-10-2026 con una «Revisión II» que
incluye un verificador CLIP, perspectiva y cobertura. En el código migrado
**no hay ninguna referencia a CLIP**; las fuentes son del 08-10-2026.

---

## 5. Límites conocidos del modelo

No son fallos de la migración, son mediciones. Cámara frontal, 12 videos con
arma y 14 de operación normal:

| nivel | detecta | falsas alarmas | precisión |
|---|---|---|---|
| `posible_atraco` o más | 8/12 (67 %) | 3/14 (21 %) | 73 % |
| `atraco_altamente_probable` | 4/12 (33 %) | 0/14 | **100 %** |

- Las **cámaras en picado no están soportadas**: 3/4 videos normales disparan.
- El AUC del detector es 0,724 con IC 95 % [0,506 – 0,904]: **roza el azar**.
  Lo único que lo mejora es reentrenar con material de este dominio.
- Leyendo por red, el peor estado cuesta **0,98 s/s**: 2 % de margen sobre
  tiempo real. Suficiente para disparos manuales, insuficiente para una cámara
  en vivo a esta resolución.
