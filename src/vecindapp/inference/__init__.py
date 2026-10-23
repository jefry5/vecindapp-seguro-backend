"""Modelo de detección de VecindApp Seguro.

Cascada sobre CPU: personas (YOLOv8n-pose) -> armas (YOLOv8s) -> fusión por
convergencia de señales. Migrado desde `CristianRMD/VecindApp_detection` el
23-10-2026.

Este paquete NO debe importarse al cargar la API: `torch`, `cv2` y
`ultralytics` se importan al nivel de módulo en los submódulos, y cargarlos
cuesta ~5 s y ~210 MB. El worker (`analizar.py`) se ejecuta como proceso
aparte:

    python -m vecindapp.inference.analizar --video 1 --sin-video

Configuración en `config_modelo.yaml` (raíz del repositorio), donde cada valor
documenta la medición que lo justifica.
"""
