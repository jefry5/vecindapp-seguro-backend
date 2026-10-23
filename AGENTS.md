# AGENTS.md — VecindApp Seguro Backend

Instrucciones para cualquier agente de IA que trabaje en este repositorio.
Documentación detallada en `README.md` y `docs/`.

## Propósito y alcance

API en Python (FastAPI) de VecindApp Seguro y, en un módulo separado, la
integración del modelo de detección. Los clientes web y móvil están en otros
repositorios.

Estado actual (ME-17): solo funcionan la app, la configuración, CORS, el
logging, los errores básicos y `GET /health`. **No existen** la autenticación,
las incidencias, las notificaciones, la base de datos, el almacenamiento ni
el modelo integrado. Pendientes: `docs/decisiones.md`.

## Estructura real

```
src/vecindapp/main.py        create_app(): middlewares, errores y rutas
src/vecindapp/api/           HTTP: health.py, errors.py
src/vecindapp/core/          config.py (Settings), logging_setup.py
src/vecindapp/services/      lógica de aplicación (vacío)
src/vecindapp/integrations/  BD, almacenamiento, notificaciones (vacío)
src/vecindapp/inference/     modelo de detección (vacío; ver docs/modelo.md)
tests/                       pytest + fastapi.testclient (HTTPX)
docs/                        decisiones, reglas, modelo, evidencias, datos, contratos
.agents/skills/              skills del proyecto
```

## Comandos (comprobados)

```bash
uv sync --locked                                          # instalar
uv run uvicorn vecindapp.main:create_app --factory --reload  # ejecutar
uv run ruff format .                                      # formato
uv run ruff check .                                       # lint
uv run mypy                                               # tipos (estricto)
uv run pytest                                             # pruebas
```

## Límites entre módulos

- `api/` valida la entrada, **autoriza en el servidor** y delega. No contiene
  reglas de negocio ni llama directamente a SDK externos.
- `services/` contiene las reglas de negocio. No importa FastAPI.
- `integrations/` contiene clientes de BD, almacenamiento y notificaciones. No
  decide reglas de negocio.
- `inference/` contiene el modelo. No se importa desde `api/` en tiempo de
  carga. No carga pesos al importar y no infiere en el bucle de eventos.
- `core/` contiene la configuración y el logging, sin lógica de dominio.
- No crees clases base, repositorios genéricos ni capas sin una necesidad
  concreta.

## Convenciones de Python

- Python 3.11, tipado completo; `mypy --strict` debe pasar.
- Ruff decide el formato y el lint (`pyproject.toml`). Línea de 100.
- Imports absolutos desde `vecindapp` (`from vecindapp.core.config import Settings`).
  Nada de imports relativos con `..`.
- Módulos y funciones en `snake_case`, clases en `PascalCase`. Nombres de
  código en inglés; documentación y mensajes al usuario en español.
- Esquemas de entrada y salida con Pydantic. No devuelvas `dict` sueltos desde
  las rutas.

## Configuración, secretos y logs

- Toda la configuración entra por `Settings` (`core/config.py`), con prefijo
  `VECINDAPP_`. Cada variable nueva se documenta en `.env.example` y en la
  tabla del README.
- Sin secretos por defecto. Usa `SecretStr` para credenciales. `.env` no se
  versiona.
- No registres tokens, contraseñas, cabeceras `Authorization`, cuerpos de
  solicitud, URLs firmadas ni datos personales.

## Dependencias

- `uv add <paquete>` o `uv add --dev <paquete>`. Nunca `pip install` en el
  entorno del proyecto.
- Commit de `pyproject.toml` y `uv.lock` juntos. Comprueba con
  `uv sync --locked`.
- No añadas SDK de proveedores, ORM ni frameworks de ML sin una decisión
  registrada en `docs/decisiones.md`.

## Reglas del producto

Texto completo en `docs/reglas-producto.md`. Resumen obligatorio:

- Detección automática, decisión de la autoridad, entrega de la notificación
  y lectura son **estados distintos**.
- El negocio consulta su información, pero **no** confirma, descarta ni
  resuelve incidencias.
- La autorización se valida en el servidor aunque el cliente oculte botones.
- "Entendido" registra la lectura. **No verifica** el evento.
- Radio de alertas cercanas: 500 m desde el establecimiento, configurable
  (`VECINDAPP_NEARBY_ALERT_RADIUS_M`).
- El piloto distribuye posibles atracos de prioridad alta.
- Los negocios cercanos **no reciben clips** de evidencia.
- Las decisiones requieren conexión y contemplan concurrencia, idempotencia y
  reintentos.
- Una integración pendiente no se presenta como funcional.

## Antes de tocar interfaces o persistencia

Lee `docs/contratos.md` antes de crear o cambiar endpoints, y `docs/datos.md`
antes de tocar la persistencia. Hoy **no hay** contratos ni modelado
autorizados: no los inventes. Si la tarea los necesita, detente y pide la
definición. Lee `docs/evidencias.md` para cualquier archivo multimedia y
`docs/modelo.md` para el modelo.

## Forma de trabajar

- Cambios pequeños y verificables. No refactorices fuera de la tarea.
- Pruebas proporcionales al cambio, centradas en el comportamiento observable
  (respuesta HTTP, permisos, reglas). No pruebes detalles internos.
- Si cambias contratos, comandos o variables, actualiza la documentación en el
  mismo cambio.
- **No inventes** resultados, métricas ni salidas del modelo. No ocultes
  fallos y no declares verificaciones que no ejecutaste. Si algo no se pudo
  comprobar, dilo.
- No subas secretos, datos personales, imágenes, videos, datasets ni pesos.

## Commits

En inglés: `tipo(ME-ID): descripción`, por ejemplo
`feat(ME-21): add incident decision endpoint`. Tipos: `feat`, `fix`, `docs`,
`test`, `refactor`, `chore`, `build`, `ci`. Antes del commit, usa la skill
`verificacion-cambios`.

## Skills

En `.agents/skills/<nombre>/SKILL.md`. Si tu agente no las descubre solo,
abre la que corresponda antes de empezar:

| Skill | Cuándo |
|---|---|
| `endpoints-api` | Crear o cambiar rutas, esquemas o permisos |
| `integracion-modelo` | Incorporar o tocar el modelo de detección |
| `persistencia-migraciones` | Base de datos, modelos ORM o migraciones |
| `evidencias-almacenamiento` | Imágenes, videos o URLs de evidencia |
| `verificacion-cambios` | Antes de cualquier commit |
