---
name: verificacion-cambios
description: Verificar y revisar un cambio en el backend de VecindApp antes de hacer commit (formato, lint, tipos, pruebas, lockfile, secretos, archivos pesados y documentación). Úsala siempre antes de crear un commit o de declarar terminada una tarea.
---

# Verificación antes del commit

## Comprobaciones (en este orden)

```bash
uv sync --locked          # el lockfile corresponde a pyproject.toml
uv run ruff format .      # formato
uv run ruff check .       # lint
uv run mypy               # tipos, modo estricto
uv run pytest             # pruebas
```

Todas deben terminar sin errores. Si una falla, corrige la causa. No uses
`# type: ignore`, `# noqa` ni `skip` para silenciarla sin justificarlo en un
comentario. Si una comprobación no se puede ejecutar (falta un servicio o
unos pesos), informa de que **no se ejecutó**; no la des por aprobada.

Si tocaste rutas o la aplicación, arranca la API y consulta `/health`:

```bash
uv run uvicorn vecindapp.main:create_app --factory
# en otra terminal: curl http://127.0.0.1:8000/health
```

## Revisión del diff

```bash
git status
git diff --staged --stat
git diff --staged
```

- Solo cambios de esta tarea. No incluyas refactorizaciones ajenas ni cambios
  previos de otra persona.
- Sin secretos: busca `password`, `secret`, `token`, `api_key`, `BEGIN` y
  URLs con credenciales. `.env` nunca se añade.
- Sin archivos pesados ni multimedia: ningún `.mp4`, imagen, dataset, `.pt`,
  `.pth` ni `.onnx`. Revisa los tamaños con `git diff --staged --stat`.
- Si cambió `pyproject.toml`, `uv.lock` va en el mismo commit.
- Si cambiaron contratos, comandos o variables: `docs/contratos.md`, el README,
  `.env.example` y AGENTS.md están actualizados.
- Las reglas de `docs/reglas-producto.md` siguen cumpliéndose.
- Nada presenta como funcional una integración pendiente.

## Commit

- Mensaje en inglés: `tipo(ME-ID): descripción`. Usa la identidad Git ya
  configurada; no la inventes ni la cambies.
- No hagas `push` ni cambies protecciones de rama salvo que se pida.

## Terminado cuando

Las cinco comprobaciones pasan (o se informa de cuál no se pudo ejecutar y por
qué), el diff revisado solo contiene la tarea y el resumen final distingue lo
funcional, lo preparado y lo pendiente.
