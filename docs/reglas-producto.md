# Reglas del producto

Reglas confirmadas para el piloto. Toda implementación debe cumplirlas. Una
prueba que las contradiga es un error del código, no de la regla.

## Estados distintos

Una incidencia pasa por estados que **no** se deben fusionar en un único campo
ni deducir unos de otros:

1. **Detección automática.** El modelo emite un evento con su clasificación
   (`possible_robbery`, `robbery_highly_likely`). Es un indicio, no un hecho.
2. **Decisión de la autoridad.** Confirmar, descartar o resolver. Solo la
   autoridad puede hacerlo.
3. **Entrega de la notificación.** Si el aviso llegó al destinatario.
4. **Lectura.** El destinatario pulsó "Entendido".

- **"Entendido" registra la lectura del destinatario. No verifica el evento**
  ni cambia la decisión de la autoridad.
- El campo `notify` del modelo es su política de aviso, no una decisión de la
  autoridad. El modelo informa `delivery: no_implementado`: no hay entrega.

## Permisos

- El **negocio** puede consultar su información, pero **no** puede confirmar,
  descartar ni resolver incidencias.
- **La autorización se valida en el servidor**, en cada solicitud, aunque el
  cliente oculte botones. Ocultar un botón no es un control de acceso.

## Alertas cercanas

- Radio inicial: **500 metros desde el establecimiento**, configurable
  (`VECINDAPP_NEARBY_ALERT_RADIUS_M`).
- El piloto distribuye **posibles atracos de prioridad alta**.
- Los negocios cercanos **no reciben clips de evidencia**.

## Decisiones de la autoridad

- Requieren conexión: no se aceptan decisiones registradas sin conexión para
  sincronizar después.
- Al implementarlas se deben contemplar **concurrencia** (dos autoridades
  sobre la misma incidencia), **idempotencia** (la misma solicitud repetida no
  produce dos decisiones) y **reintentos** del cliente.

## Honestidad del sistema

- No se presenta una integración pendiente como funcional: ni en la API, ni
  en `/health`, ni en la documentación, ni en las respuestas de los agentes.
