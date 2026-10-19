---
name: persistencia-migraciones
description: Añadir o cambiar la base de datos de VecindApp (motor, conexión, modelos ORM, tablas, consultas o migraciones). Úsala antes de escribir cualquier código que lea o guarde datos de forma persistente.
---

# Persistencia y migraciones

## Consulta primero

- `docs/datos.md`: estado del modelado y reglas.
- `docs/decisiones.md`: motor y herramienta elegidos, si los hay.
- `docs/reglas-producto.md`: estados separados, idempotencia y concurrencia.
- `docs/evidencias.md`: cómo se guardan las referencias multimedia.

## Estado real

**No hay** motor elegido, modelado autorizado, conexión ni migraciones. No hay
comandos de migración en este repositorio.

## Precondición

Hay un motor registrado en `docs/decisiones.md` y un modelado autorizado en
`docs/datos.md` que cubre las tablas de la tarea. Si falta, **detente**: no
elijas el motor ni crees tablas de negocio por suposición. Pide la definición.

## Procedimiento (cuando la precondición se cumpla)

1. Registra en `docs/decisiones.md` el driver, el ORM y la herramienta de
   migraciones, con su motivo. Instálalos con `uv add`.
2. La URL de conexión entra por `Settings` como `SecretStr` y sin valor por
   defecto con credenciales. Añádela a `.env.example` vacía o con un valor
   local sin secretos.
3. El código de acceso va en `src/vecindapp/integrations/`. `services/` lo
   usa con funciones concretas, sin un repositorio genérico.
4. Las migraciones viven en este repositorio. Cada cambio de esquema tiene su
   migración, revisada a mano antes del commit.
5. Documenta en el README los comandos exactos para crear y aplicar
   migraciones, una vez comprobados.
6. Modela por separado la detección, la decisión, la entrega y la lectura.
   Para las decisiones, añade una restricción de unicidad o idempotencia y
   control de concurrencia.
7. Evidencias: referencia persistente + metadatos, nunca binarios ni URLs firmadas.
8. Si `/health` va a informar de la BD, debe hacer una comprobación real (por
   ejemplo, `SELECT 1` con un tiempo límite) y decir con claridad qué falló.

## Restricciones

- Las migraciones no se editan una vez aplicadas en un entorno compartido; se
  crea una nueva.
- Ni datos reales ni personales en las semillas ni en las pruebas.
- No registres la URL de conexión ni los parámetros de las consultas con datos
  personales.

## Pruebas

- Cada migración se aplica sobre una base vacía (y se revierte, si la
  herramienta lo permite).
- Pruebas de comportamiento de las reglas: una decisión repetida no se duplica
  y dos decisiones concurrentes resuelven el conflicto.
- Si la prueba requiere un motor no disponible, se omite con un motivo y se informa.

## Terminado cuando

- `docs/datos.md` refleja el esquema real y los comandos están en el README.
- Las migraciones se aplican desde cero sin errores.
- La skill `verificacion-cambios` pasa completa.
