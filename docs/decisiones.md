# Decisiones técnicas

## Tomadas en ME-17

Son decisiones reversibles. Si cambias alguna, actualiza este archivo.

| Decisión | Motivo | Cómo revertir |
|---|---|---|
| **Python 3.11** (`requires-python = ">=3.11,<3.12"`, `.python-version`) | Es el intérprete donde el modelo de detección está **probado de verdad**: torch 2.14.1+cpu, torchvision 0.29.1+cpu, ultralytics 8.4.184, opencv-python 5.0.0.93, lap 0.5.13, numpy 2.4.6. El 23-10-2026 se ejecutó el circuito completo (endpoint → Cloudinary → detección → clip → Supabase) sobre 3.11. La decisión anterior era 3.13, pero sólo se había comprobado que las *wheels resolvían*, no que la inferencia funcionara: torch, opencv y ultralytics traen código compilado, y resolver no es ejecutar. Se fija una sola versión menor para que backend y modelo compartan intérprete | Cambiar `requires-python`, `.python-version`, `target-version` de Ruff y `python_version` de mypy, ejecutar `uv lock`, y **volver a correr el modelo** en la versión nueva antes de darla por buena |
| **uv** con `uv.lock` versionado | Entorno y bloqueo reproducibles con una sola herramienta | — |
| **Motor de BD, ORM y migraciones (ME-68)** | PostgreSQL / Supabase como base de datos principal (con SQLite en memoria para tests unitarios). ORM **SQLAlchemy 2.0** con tipado estricto (`Mapped[...]`, `mapped_column[...]`), driver **`psycopg` (v3)** y migraciones con **Alembic**. Motivo: estándar maduro, seguro, totalmente compatible con `mypy --strict`, soporte nativo para arrays/JSON y escalabilidad en Supabase | Cambiar driver/ORM en pyproject.toml y adaptar la capa `integrations/db/` |
| **Estructura** `src/vecindapp/{api,core,services,integrations,inference}` | Separa HTTP, configuración, lógica, exterior y modelo sin crear capas ni abstracciones aún innecesarias | Mover módulos; no hay código que dependa de ellos |
| Fábrica `create_app()` y `uvicorn --factory` | No construir la app ni leer configuración al importar; las pruebas crean apps con su propia configuración | — |
| Configuración con `pydantic-settings`, prefijo `VECINDAPP_` | Validación al arrancar y sin colisiones con otras variables | — |
| CORS solo con orígenes explícitos, sin `*` | Los clientes web y móvil se conocen; `*` con credenciales no es válido | — |
| OpenAPI solo en `development` | No exponer la superficie de la API en producción por defecto | Cambiar `Settings.docs_enabled` |
| Errores con el formato por defecto de FastAPI (`{"detail": ...}`) | No hay contrato de errores acordado y no se inventa uno. Solo se evita filtrar trazas en los 500 | Cuando exista contrato, ver [contratos.md](contratos.md) |
| `/health` sin comprobaciones de dependencias | No hay dependencias que comprobar. Afirmar lo contrario sería falso | Añadir comprobaciones reales cuando existan |
| **El código del modelo no se copia en ME-17** | Licencia AGPL-3.0 pendiente de decisión y versión de referencia sin fijar. Ver [modelo.md](modelo.md) | Seguir el procedimiento de [modelo.md](modelo.md#procedimiento-de-incorporación) |
| Sin SDK de almacenamiento ni motor de base de datos | No hay elección confirmada | Ver [evidencias.md](evidencias.md) y [datos.md](datos.md) |

## Pendientes

| Decisión | Quién | Bloquea |
|---|---|---|
| **Modelado de datos autorizado (ME-68)** | Especificado en `ME-ContratosAPI.pdf` (I1-I4); documentado en `docs/datos.md`. | Actualizar `docs/datos.md` si cambian contratos |
| Proveedor de almacenamiento de evidencias (S3, Cloudflare R2 u otro) | Equipo | Subida y consulta de clips. Ver [evidencias.md](evidencias.md) |
| Licencia del repositorio y del modelo (AGPL-3.0 vs. exportar a ONNX, licencia comercial o detector permisivo) | Equipo | Incorporación del modelo. Ver [modelo.md](modelo.md) |
| Dónde corre la inferencia (agente local en el negocio, servidor o ambos) y cómo llegan los eventos a la API | Equipo | Diseño de `inference/` y del endpoint de ingesta |
| Contratos de API y formato de errores | Equipo + clientes web/móvil | Cualquier endpoint funcional. Ver [contratos.md](contratos.md) |
| Autenticación, roles (autoridad, negocio, vecino) y autorización | Equipo | Cualquier endpoint con datos |
| Proveedor y canal de notificaciones | Equipo | Entrega de alertas |
| Despliegue (plataforma, contenedor, CI) | Equipo | Producción |
