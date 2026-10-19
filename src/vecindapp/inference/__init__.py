"""Punto de integración del modelo de detección.

El código del modelo (ME-15/ME-16) todavía no está en este repositorio; ver
docs/modelo.md. Cuando se incorpore:

- no cargar pesos ni importar torch/ultralytics al importar este paquete;
- no ejecutar inferencia en el bucle de eventos de la API;
- no exponer endpoints que simulen una detección.
"""
