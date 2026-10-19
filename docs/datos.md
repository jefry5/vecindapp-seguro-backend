# Modelo de datos y migraciones

## Estado

**Sin definir.** No hay un motor de base de datos elegido ni un modelado
autorizado. No hay tablas, modelos ORM, conexión ni migraciones. No se elige
motor ni se crean tablas de negocio por suposición.

## Cuando se defina

- El modelado autorizado se documenta aquí, o se enlaza desde aquí, antes de
  escribir código de persistencia.
- Las migraciones viven en **este repositorio**. La herramienta depende del
  motor y del ORM que se elijan.
- El código de acceso a datos va en `src/vecindapp/integrations/`. La lógica
  de `services/` no construye consultas SQL.
- Las evidencias se guardan como referencia + metadatos, nunca como binario
  (ver [evidencias.md](evidencias.md)).
- Los estados de detección, decisión, entrega y lectura se modelan por
  separado (ver [reglas-producto.md](reglas-producto.md)).
- Las decisiones de la autoridad necesitan un mecanismo de concurrencia e
  idempotencia (por ejemplo, una restricción única o una versión de fila). Se
  diseña con el modelado.
- Cuando exista base de datos, `/health` solo informará de ella si la
  comprueba de verdad.

La skill `.agents/skills/persistencia-migraciones/` detalla el procedimiento.
