# VecindApp Seguro — Backend

API en Python (FastAPI) de VecindApp Seguro y, en un módulo separado, el modelo
de detección. Los clientes web y móvil están en otros repositorios y consumen
esta API.

> **Estado:** funciona la API `/api/v1` sobre PostgreSQL de Supabase: acceso y
> cuenta, negocio, equipos y cámaras, incidencias, decisiones de la autoridad,
> avisos y sincronización. Las detecciones que guarda el modelo se importan
> solas. **No están implementados** los flujos que dependen de terceros
> (verificación por correo, recuperación de contraseña, notificaciones push)
> ni el límite de intentos (429). Ver [Pendientes](#pendientes).

La referencia de cada endpoint (verbo, URL, body, cabeceras y autorización)
está en [ENDPOINTS.md](ENDPOINTS.md).

## Requisitos

- [uv](https://docs.astral.sh/uv/) 0.13 o superior. Gestiona el entorno, las
  dependencias y el intérprete.
- Python 3.11. Si no lo tienes, `uv` lo descarga en su caché sin tocar el
  Python del sistema. Es la versión donde el modelo está probado; ver
  [docs/decisiones.md](docs/decisiones.md).
- Git.
- Un proyecto de [Supabase](https://supabase.com/) (el plan gratuito basta) o
  la cadena de conexión del proyecto del equipo.

Instalar uv (Windows, PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Linux/macOS: `curl -LsSf https://astral.sh/uv/install.sh | sh`.

## Levantar el backend

### 1. Instalar

```bash
git clone https://github.com/jefry5/vecindapp-seguro-backend.git
cd vecindapp-seguro-backend
uv sync --locked          # crea .venv con las versiones exactas de uv.lock
```

`--locked` falla si `uv.lock` no corresponde a `pyproject.toml`, en lugar de
actualizarlo sin avisar.

### 2. Configurar `.env`

```bash
cp .env.example .env      # PowerShell: Copy-Item .env.example .env
```

Rellena las dos variables obligatorias. El resto ya trae valores válidos
para desarrollo; cada una está explicada en [`.env.example`](.env.example).

- **`VECINDAPP_DATABASE_URL`**: en el panel de Supabase, botón **Connect →
  Session pooler**. Copia la cadena, cambia `postgresql://` por
  `postgresql+psycopg://` y pon la contraseña de la base:

  ```
  postgresql+psycopg://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres
  ```

  No sirven la URL `https://<ref>.supabase.co`, el *Transaction pooler*
  (puerto 6543) ni la conexión directa `db.<ref>.supabase.co`, que en el plan
  gratuito suele ser solo IPv6.
- **`VECINDAPP_SECRET_KEY`**: firma las invitaciones de autoridades. Genera
  una con:

  ```bash
  uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
  ```

### 3. Preparar la base de datos

Solo la primera vez en cada proyecto de Supabase. **Si te conectas a uno que
ya está preparado (el del equipo), sáltate este paso.**

```bash
uv run alembic upgrade head                       # crea las 25 tablas del backend
uv run python -m vecindapp.integrations.db.seed   # carga los datos de ejemplo
```

Y crea la tabla `eventos`, donde escribe el modelo: pega
[`supabase_tabla_eventos.sql`](supabase_tabla_eventos.sql) en el **SQL Editor**
de Supabase y ejecútalo. Alembic no gestiona esa tabla (ver
[Base de datos](#base-de-datos)).

El seed muestra las contraseñas de las cuentas de ejemplo y un código de
invitación **una sola vez**: guárdalos. En la base solo quedan sus hashes.

### 4. Arrancar

```bash
uv run uvicorn vecindapp.main:create_app --factory --reload
```

### 5. Comprobar

- <http://127.0.0.1:8000/health> → `{"status": "ok"}`. Solo indica que el
  proceso responde; **no** comprueba la base de datos.
- <http://127.0.0.1:8000/docs>: documentación interactiva (solo con
  `VECINDAPP_ENVIRONMENT=development`). Para Postman, importa
  <http://127.0.0.1:8000/openapi.json>.
- `POST /api/v1/access/sessions` con una cuenta del seed devuelve un token
  `session`; las demás rutas lo piden como `Authorization: Bearer <session>`.
  Ver [ENDPOINTS.md](ENDPOINTS.md).

### Problemas frecuentes

| Síntoma | Causa |
|---|---|
| `/api/v1/...` responde 503 `SERVICE_UNAVAILABLE` | Falta `VECINDAPP_DATABASE_URL` en `.env` |
| Validar invitación o registrar autoridad responde 503 | Falta `VECINDAPP_SECRET_KEY` |
| La API no arranca y nombra una variable | Esa variable tiene un valor no válido en `.env` |
| Error de conexión al migrar o arrancar | La URL no es la del *Session pooler* o la contraseña tiene `@ / ? #` sin codificar (`%40 %2F %3F %23`) |
| `relation "accounts" does not exist` | Falta `uv run alembic upgrade head` |
| El seed dice "Los datos de ejemplo ya existen" | Ya se cargaron antes; las contraseñas no se vuelven a mostrar |
| El log avisa "No existe la tabla eventos" | Falta ejecutar `supabase_tabla_eventos.sql`; el resto de la API funciona |

## Configuración

La API lee las variables con prefijo `VECINDAPP_` del entorno o de `.env`.
`.env` no se versiona. Si una variable no es válida, la aplicación no arranca
y muestra cuál es. La referencia comentada es [`.env.example`](.env.example).

| Variable | Por defecto | Uso |
|---|---|---|
| `VECINDAPP_DATABASE_URL` | vacío | **Obligatoria.** PostgreSQL de Supabase (`postgresql+psycopg://`, Session pooler). SQLite solo para pruebas |
| `VECINDAPP_SECRET_KEY` | vacío | **Obligatoria para registrar autoridades.** Firma los tokens de invitación |
| `VECINDAPP_ENVIRONMENT` | `development` | `development`, `test` o `production`. `/docs` solo se publica en `development` |
| `VECINDAPP_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `VECINDAPP_CORS_ALLOWED_ORIGINS` | vacío (sin CORS) | Orígenes exactos separados por comas. Se rechaza `*` |
| `VECINDAPP_NEARBY_ALERT_RADIUS_M` | `500` | Radio de los avisos cercanos, en metros |
| `VECINDAPP_SESSION_TTL_HOURS` | `12` | Duración de una sesión |
| `VECINDAPP_SESSION_REMEMBER_DAYS` | `30` | Duración de una sesión iniciada con `remember: true` |
| `VECINDAPP_INVITATION_TOKEN_TTL_MINUTES` | `30` | Validez del token que devuelve la validación de una invitación |
| `VECINDAPP_IDEMPOTENCY_TTL_HOURS` | `24` | Cuánto se recuerda una `Idempotency-Key` |
| `VECINDAPP_PASSWORD_MIN_LENGTH` | `8` | Longitud mínima de contraseña (no menos de 8) |
| `VECINDAPP_PAGE_SIZE_DEFAULT` | `20` | Tamaño de página sin `limit` |
| `VECINDAPP_PAGE_SIZE_MAX` | `100` | `limit` máximo |
| `VECINDAPP_DISMISSAL_REASONS` | `incorrect_detection,no_risk_observed,duplicate,other` | Motivos de descarte aceptados (catálogo provisional) |
| `VECINDAPP_MODEL_EVENTS_TABLE` | `eventos` | Tabla donde escribe el modelo |
| `VECINDAPP_MODEL_PRODUCER_ID` | `prd-modelo-local` | Productor al que se atribuyen sus filas |
| `VECINDAPP_MODEL_CAMERA_ID` | `cam-01` | Cámara a la que se atribuyen (debe coincidir con `config_modelo.yaml`) |
| `VECINDAPP_MODEL_FIXED_ATTENDANTS` | `1` | Atendientes que se restan a las personas detectadas para contar atacantes |
| `VECINDAPP_MODEL_IMPORT_BATCH_SIZE` | `100` | Filas por pasada de importación |
| `VECINDAPP_MODEL_IMPORT_INTERVAL_SECONDS` | `0` (`10` en `.env.example`) | Cada cuántos segundos la API importa lo nuevo. `0` la desactiva |
| `VECINDAPP_PUSH_DISPATCH_INTERVAL_SECONDS` | `0` (`5` en `.env.example`) | Cada cuántos segundos se envían las notificaciones push pendientes. `0` lo desactiva |
| `VECINDAPP_EXPO_PUSH_ACCESS_TOKEN` | vacío | Opcional: token de Expo si el proyecto exige envíos firmados |
| `VECINDAPP_CLOUDINARY_CLOUD_NAME` | vacío | Cuenta de Cloudinary cuyos clips se entregan en H.264 con `?codec=h264`. No es secreta. Vacía, se usa la cuenta de `CLOUDINARY_URL`; sin ninguna, no se transforma |

El servicio del modelo usa además `VECINDAPP_MAX_ANALISIS`, `CLOUDINARY_*` y
`SUPABASE_*`. La API `/api/v1` no las necesita: ver
[Modelo de detección](#modelo-de-detección).

## Base de datos

PostgreSQL de Supabase con **SQLAlchemy 2.0**, driver **psycopg 3** y
migraciones con **Alembic**. Las pruebas usan SQLite.

- **Tablas del backend (25):** las crea la migración
  [`0001_initial_schema.py`](migrations/versions/0001_initial_schema.py) a
  partir de [`integrations/db/models.py`](src/vecindapp/integrations/db/models.py).
- **RLS activado sin políticas** en todas ellas: la API pública de Supabase
  (claves `anon` y `publishable`) no puede leerlas; solo el backend, con su
  conexión directa. El panel de Supabase sí las muestra.
- **Tabla `eventos`:** es del servicio del modelo y se crea con
  [`supabase_tabla_eventos.sql`](supabase_tabla_eventos.sql). Alembic la
  ignora (no la crea ni la borra) y el backend solo la lee, en
  [`integrations/model_events.py`](src/vecindapp/integrations/model_events.py).
  Con la API levantada, cada `VECINDAPP_MODEL_IMPORT_INTERVAL_SECONDS` se
  convierten sus filas nuevas en eventos, evidencias y avisos. También se
  puede lanzar a mano:

  ```bash
  uv run python -m vecindapp.services.model_import            # una pasada
  uv run python -m vecindapp.services.model_import --loop 10  # cada 10 s
  ```

```bash
uv run alembic upgrade head                           # aplicar migraciones pendientes
uv run alembic check                                  # ¿coinciden modelos y base?
uv run alembic revision --autogenerate -m "mensaje"  # generar nueva migración
uv run alembic downgrade -1                           # revertir última migración
```

### Datos de ejemplo

`uv run python -m vecindapp.integrations.db.seed` crea, si no existen:

| Dato | Ids | Para qué |
|---|---|---|
| Institución y región | `inst-demo`, `reg-demo` | La autoridad solo ve los negocios de sus regiones |
| Productor del modelo | `prd-modelo-local` | La API solo acepta detecciones de productores registrados |
| Negocio con equipo y cámara | `business-001`, `dev-01`, `cam-01` | Recibe las detecciones del modelo (coincide con `config_modelo.yaml`) |
| Negocio vecino a ~180 m | `biz-vecino-demo` | Prueba los avisos cercanos (radio de 500 m) |
| Cuentas | `negocio@`, `vecino@`, `autoridad@example.test` | Una por rol; contraseñas al azar, mostradas una vez |
| Invitación | `VCN-…` (5 usos, 30 días) | Registrar más autoridades |

Con `--password <valor>` las tres cuentas usan esa contraseña. Todo es
ficticio (dominio `example.test`).

### Administración local

No hay panel de administración: los ámbitos, equipos e invitaciones se crean
con comandos.

```bash
uv run python -m vecindapp.services.admin create-institution "Comisaría Centro"
uv run python -m vecindapp.services.admin create-region "Lima Centro"
uv run python -m vecindapp.services.admin assign-region <business_id> <region_id>
uv run python -m vecindapp.services.admin create-device <business_id> "NVR principal"
uv run python -m vecindapp.services.admin assign-producer <camera_id> <producer_id>
uv run python -m vecindapp.services.admin create-invitation <institution_id> --region <region_id> --uses 5 --days 30
```

Un negocio registrado por la API nace sin región (ninguna autoridad lo ve
hasta `assign-region`) y sin equipos (no puede registrar cámaras hasta
`create-device`). Una cámara sin productor no recibe detecciones.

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
├── main.py             create_app(): middlewares, errores, rutas e importación en segundo plano
├── enums.py            valores cerrados del dominio (roles, estados, tipos)
├── api/                capa HTTP: health, errores, dependencias (sesión Bearer y BD)
│   ├── v1/             rutas /api/v1: access, context, events, notices
│   └── ejecutar_modelo.py   rutas que lanzan el modelo
├── schemas/            esquemas Pydantic de entrada y salida de /api/v1
├── services/           reglas de negocio (sin FastAPI); admin.py y model_import.py son comandos
├── core/               configuración, logging y seguridad (hash de contraseñas y tokens)
├── integrations/
│   ├── db/             modelos SQLAlchemy, sesión y seed
│   ├── model_events.py lectura de la tabla `eventos`
│   └── publicar.py     subida del modelo a Cloudinary y Supabase
└── inference/          modelo de detección
migrations/             migraciones de Alembic
tests/                  pruebas con pytest + TestClient (HTTPX)
docs/                   decisiones, reglas del producto, modelo, evidencias, datos
.agents/skills/         skills para agentes de IA (ver AGENTS.md)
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

No hace falta para probar la API: `/api/v1` trabaja con lo que ya está en la
base de datos.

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
vídeo. La API la importa como evento (ver [Base de datos](#base-de-datos)).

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

## Pendientes

- **Servicios de terceros:** verificación de correo y recuperación de
  contraseña (proveedor de correo). Las notificaciones push van por Expo Push
  (ver `VECINDAPP_PUSH_DISPATCH_INTERVAL_SECONDS`); sin NTF-RETRY ni NTF-STATUS.
- **Límite de intentos** (429 `RATE_LIMITED`) en login y registro.
- **Catálogo definitivo** de motivos de descarte (hoy es provisional).
- **Ciclo de vida de los eventos** (cuándo caducan): sin política acordada.
- Licencia del repositorio y del modelo, y despliegue.

El detalle de las decisiones está en [docs/decisiones.md](docs/decisiones.md)
y las reglas del producto en [docs/reglas-producto.md](docs/reglas-producto.md).

## Desarrollo con agentes de IA

Lee [AGENTS.md](AGENTS.md). Las skills del proyecto están en
[`.agents/skills/`](.agents/skills/).
