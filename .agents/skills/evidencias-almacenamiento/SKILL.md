---
name: evidencias-almacenamiento
description: Manejar evidencias multimedia de VecindApp (clips e imágenes de incidencias), su subida, su referencia persistente, sus metadatos o sus URLs firmadas en un almacenamiento externo. Úsala para cualquier tarea que toque archivos de evidencia o el proveedor de almacenamiento.
---

# Evidencias en almacenamiento externo

## Consulta primero

- `docs/evidencias.md`: reglas y estado.
- `docs/reglas-producto.md`: quién puede ver clips (los negocios cercanos no).
- `docs/datos.md`: dónde se guardan la referencia y los metadatos.
- `docs/modelo.md`: hoy el modelo deja `evidence_url` como ruta local.

## Estado real

Proveedor **sin definir**. No hay SDK, cliente ni configuración de
almacenamiento en este repositorio.

## Precondición

Para integrar un proveedor debe estar registrado en `docs/decisiones.md`. Si
no lo está, no instales ningún SDK (boto3, cloudflare, etc.). Solo puedes
trabajar en lo que no depende del proveedor y debes informar del bloqueo.

## Procedimiento (cuando haya proveedor)

1. Registra la decisión y añade el SDK con `uv add`.
2. Las credenciales, el bucket y la región entran por `Settings` (`SecretStr`
   para los secretos) y se documentan en `.env.example` sin valores reales.
3. El cliente va en `src/vecindapp/integrations/`, con funciones concretas:
   subir, generar una URL firmada y borrar. `services/` recibe y devuelve la
   referencia persistente y no importa el SDK.
4. Persistencia: guarda la referencia (bucket/clave o equivalente) y los
   metadatos (tipo, tamaño, duración, SHA-256, fecha, incidencia, cámara).
   Nunca el binario y nunca una URL firmada como única referencia.
5. Las URLs firmadas se generan al consultar, con caducidad corta, y solo
   después de autorizar en el servidor al solicitante sobre esa incidencia.
6. El bucket es privado. Valida el tipo y el tamaño en la subida.

## Restricciones

- Los negocios cercanos nunca reciben clips ni referencias que permitan obtenerlos.
- No registres URLs firmadas ni credenciales en los logs.
- No subas evidencias reales ni clips de prueba al repositorio. Para las
  pruebas, usa bytes sintéticos generados en el propio test.

## Pruebas

- Sin red: sustituye el cliente del proveedor en `integrations/` por una
  implementación en memoria definida en la prueba.
- Cubre: un rol sin permiso no obtiene una URL; un negocio cercano no recibe
  clips; lo persistido es la referencia, no la URL firmada.

## Terminado cuando

- `docs/evidencias.md` refleja el proveedor y el formato de la referencia.
- Las pruebas de autorización pasan.
- La skill `verificacion-cambios` pasa completa.
