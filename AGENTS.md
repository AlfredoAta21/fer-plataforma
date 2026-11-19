# Convenciones del proyecto FER

## Arquitectura

- Mantén un monolito modular y local. Usa React con TypeScript y Vite en `frontend/`, FastAPI y SQLModel con SQLite en `backend/app/`, y procesos de inferencia separados en `backend/workers/`.
- Mantén las rutas HTTP en `api/`, los modelos de persistencia en `models/`, la validación de API en `schemas/`, SQLite en `database/` y la lógica compartida en `services/`.
- Mantén las dependencias FER fuera del proceso FastAPI. Fija las versiones verificadas de los adaptadores por entorno y registra el modelo, revisión de los pesos, dispositivo y motor de cada prueba.
- Usa `snake_case` en Python y `camelCase` para variables y funciones en TypeScript. Escribe los textos de la interfaz, instrucciones y resultados del estudio en español. Conserva los nombres originales de las clases de cada herramienta.

## Metodología

- Produce una sola secuencia de fotogramas. Genera un `frame_id`, registra el timestamp y calcula SHA-256 de los bytes originales. Entrega a ambos workers la misma entrada y verifica el hash antes de decodificarla. Una pérdida de captura o de cola se registra explícitamente para conservar el pareo.
- Mantén los bytes originales inmutables. Registra decodificación, recorte, detección, tamaño, alineación, canales y normalización que aplique cada herramienta. Mantén fijo y documentado el criterio para elegir el rostro antes de recolectar datos.
- Guarda `frame_id`, herramienta, modelo, estado, conteo de rostros, etiqueta original, puntuaciones originales, tiempo y transformaciones. Conserva las clases adicionales y el vector original aunque el análisis use seis emociones. La correspondencia de etiquetas ocurre después de persistir los resultados originales. Interpreta las puntuaciones según la salida documentada de cada modelo.
- Registra `no_face`, `multiple_faces` y `error` como estados explícitos, con puntuaciones nulas cuando no haya un único resultado utilizable. Las entradas inválidas y los fallos deben ser visibles en el diagnóstico. Usa timestamps UTC para los fotogramas y enlaza predicciones y autoinformes con la presentación del estímulo.
- Mide en el equipo objetivo el tiempo de inicio, latencia, tasa sostenida y pérdidas de fotogramas. Empieza con CPU. La estrategia en tiempo real o diferida depende del piloto de rendimiento y del consentimiento para cualquier retención temporal.

## Privacidad y operación

- Solicita consentimiento explícito antes de invocar `getUserMedia` y detén las pistas de cámara al abandonar o finalizar la sesión. Mantén desactivado el almacenamiento persistente de imágenes por defecto.
- Mantén datos de participantes, imágenes de sesiones, bases de datos y modelos descargados fuera de Git. Usa imágenes sintéticas en pruebas. Para datos reales, usa una ruta local fuera del árbol del proyecto y códigos pseudónimos.
- Ejecuta inferencia local y sin transferir datos de participantes a servicios externos. Solicita autorización antes de descargar pesos de gran tamaño. Fija su origen y verifica el archivo. Inicializa los modelos con pesos locales.
- Mantén los servidores ligados a loopback. Requiere autorización del usuario para publicar, desplegar o crear un repositorio remoto.
- Reproduce las pruebas del README antes de cerrar un cambio. Documenta los límites de los resultados y conserva evidencia verificable en `docs/` únicamente si la prueba usa datos sintéticos.
