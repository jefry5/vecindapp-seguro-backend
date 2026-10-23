# VecindApp Seguro — Backend

CLOUDINARY_URL=cloudinary://163672787993468:HDxytyPSVG1tCb2K2h8Pz64ZhJU@jjnzmvat
CLOUDINARY_CARPETA_CLIPS=vecindapp/evidencias


API en Python (FastAPI) de VecindApp Seguro. En este mismo repositorio se
integrará el modelo de detección, en un módulo separado. Los clientes web y
móvil están en otros repositorios y consumen esta API.

> **Estado (ME-17):** configuración inicial. Solo funcionan la aplicación,
> la configuración, CORS, el logging, el manejo básico de errores y `/health`.
> No hay autenticación, incidencias, notificaciones, base de datos,
> almacenamiento ni modelo integrados. Ver [Decisiones pendientes](#decisiones-pendientes).

## Requisitos

- [uv](https://docs.astral.sh/uv/) 0.13 o superior. Gestiona el entorno, las
  dependencias y el intérprete.
- Python 3.11. Si no lo tienes, `uv` lo descarga en su caché sin tocar el
  Python del sistema. Es la versión donde el modelo está probado; ver
  [docs/decisiones.md](docs/decisiones.md).
- Git.

Instalar uv (Windows, PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Linux/macOS: `curl -LsSf https://astral.sh/uv/install.sh | sh`.

## Instalación desde un clon limpio

```bash
git clone https://github.com/jefry5/vecindapp-seguro-backend.git
cd vecindapp-seguro-backend
uv sync --locked          # crea .venv con las versiones exactas de uv.lock
cp .env.example .env      # PowerShell: Copy-Item .env.example .env
```

`--locked` falla si `uv.lock` no corresponde a `pyproject.toml`, en lugar de
actualizarlo sin avisar.

## Configuración

Variables con prefijo `VECINDAPP_`, leídas del entorno o de `.env`. `.env` no
se versiona. La referencia es [`.env.example`](.env.example):

| Variable | Por defecto | Uso |
|---|---|---|
| `VECINDAPP_ENVIRONMENT` | `development` | `development`, `test` o `production`. OpenAPI solo se publica en `development` |
| `VECINDAPP_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `VECINDAPP_CORS_ALLOWED_ORIGINS` | vacío (sin CORS) | Orígenes exactos separados por comas. Se rechaza `*` |
| `VECINDAPP_NEARBY_ALERT_RADIUS_M` | `500` | Radio de alertas cercanas en metros. Todavía no lo usa ningún módulo |

Si una variable no es válida, la aplicación no arranca y muestra cuál es.

## Ejecutar la API

```bash
uv run uvicorn vecindapp.main:create_app --factory --reload
```

- Salud: <http://127.0.0.1:8000/health> → `{"status": "ok"}`
- OpenAPI (solo en `development`): <http://127.0.0.1:8000/docs> y
  <http://127.0.0.1:8000/openapi.json>

`/health` solo indica que el proceso responde. **No** comprueba base de
datos, almacenamiento ni modelo, porque todavía no existen.

## Verificaciones

```bash
uv run ruff format .        # formato
uv run ruff check .         # lint  (--fix corrige lo automático)
uv run mypy                 # tipos (modo estricto, src/ y tests/)
uv run pytest               # pruebas
```

Antes de un commit, ejecuta las cuatro sin errores. Para comprobar solo el
formato, sin modificar archivos: `uv run ruff format --check .`.

## Estructura

```
src/vecindapp/
├── main.py           fábrica create_app(): middlewares, errores y rutas
├── api/              capa HTTP: rutas, esquemas, errores (health.py, errors.py)
├── core/             configuración (config.py) y logging (logging_setup.py)
├── services/         lógica de aplicación (vacío)
├── integrations/     base de datos, almacenamiento, notificaciones (vacío)
└── inference/        integración del modelo de detección (vacío)
tests/                pruebas con pytest + TestClient (HTTPX)
docs/                 decisiones, reglas del producto, modelo, evidencias, contratos
.agents/skills/       skills para agentes de IA (ver AGENTS.md)
```

Los límites entre módulos están en [AGENTS.md](AGENTS.md#límites-entre-módulos).

## Dependencias

```bash
uv add <paquete>            # dependencia de ejecución
uv add --dev <paquete>      # herramienta de desarrollo
uv lock --upgrade-package <paquete>   # actualizar una sola dependencia
```

Versiona siempre `pyproject.toml` y `uv.lock` juntos.

## Modelo de detección

**Incorporado el 23-10-2026**, migrado desde `CristianRMD/VecindApp_detection`.
Vive en `src/vecindapp/inference/` y sus pesos en `models/`, versionados en
este repositorio. Ver [INFORME-MIGRACION.md](INFORME-MIGRACION.md) para las
reglas que se omitieron al traerlo, y [docs/modelo.md](docs/modelo.md) para lo
que hace.

### Probarlo desde un clon limpio

Lo que **sí** funciona sin configurar nada:

```bash
uv sync --locked
uv run uvicorn vecindapp.main:create_app --factory --reload

curl http://127.0.0.1:8000/videos
curl -X POST http://127.0.0.1:8000/ejecutar-modelo/video/1
```

El endpoint responde `202` al instante y lanza el modelo en un proceso aparte.
Los vídeos de `videos_cloudinary.json` son de **entrega pública**, así que el
análisis y la detección funcionan sin credenciales. El resultado aparece en
`logs/`.

Lo que **no** funciona sin configurar: publicar la evidencia. El clip se queda
en `eventos/` y el log avisa:

```
[cloudinary] sin CLOUDINARY_URL: clip solo en disco
[supabase]   sin credenciales: evento solo en disco
```

### Para el circuito completo

Hacen falta tres cosas, ninguna incluida en el repositorio:

1. **Una cuenta de Cloudinary.** Settings > API Keys. La carpeta de destino la
   fija `CLOUDINARY_CARPETA_CLIPS`.
2. **Un proyecto de Supabase con la tabla creada.** Pega
   [`supabase_tabla_eventos.sql`](supabase_tabla_eventos.sql) en su SQL Editor
   y ejecútalo. La clave debe ser secreta (`sb_secret_...` o `service_role`),
   no la `anon`.
3. **Un `.env`** con esos valores. Copia `.env.example` y rellénalo.

Con eso, un `POST /ejecutar-modelo/video/1` deja el clip en Cloudinary y una
fila en la tabla `eventos`, con `clip_public_id` y `clip_url` apuntando al
vídeo. Eso es lo que consumirá el endpoint de consulta.

### Rutas

| método | ruta | qué hace |
|---|---|---|
| `POST` | `/ejecutar-modelo/video/{n}` | dispara el análisis y responde 202 |
| `GET` | `/videos` | qué números hay disponibles |
| `GET` | `/ejecuciones` | qué se está analizando ahora |

`{n}` es una clave de `videos_cloudinary.json`, que se relee en cada petición:
puedes añadir vídeos sin reiniciar la API.

### Límites conocidos

Medido sobre cámara frontal, 12 vídeos con arma y 14 de operación normal:

| nivel | detecta | falsas alarmas |
|---|---|---|
| `posible_atraco` o más | 8/12 (67 %) | 3/14 (21 %) |
| `atraco_altamente_probable` | 4/12 (33 %) | **0/14** |

Las cámaras en picado **no están soportadas**: 3 de 4 vídeos normales disparan.
Cada análisis ocupa ~600 MB de RAM; el tope simultáneo lo fija
`VECINDAPP_MAX_ANALISIS`.

## Decisiones pendientes

Resumen. El detalle está en [docs/decisiones.md](docs/decisiones.md):

- Motor de base de datos y modelado de datos → [docs/datos.md](docs/datos.md).
- Proveedor de almacenamiento de evidencias → [docs/evidencias.md](docs/evidencias.md).
- Incorporación del modelo y licencia del repositorio → [docs/modelo.md](docs/modelo.md).
- Contratos de API y formato de errores → [docs/contratos.md](docs/contratos.md).
- Autenticación y autorización, notificaciones y despliegue.

Las reglas del producto que debe cumplir toda implementación están en
[docs/reglas-producto.md](docs/reglas-producto.md).

## Desarrollo con agentes de IA

Lee [AGENTS.md](AGENTS.md). Las skills del proyecto están en
[`.agents/skills/`](.agents/skills/).
