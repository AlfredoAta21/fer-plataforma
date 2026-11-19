# Diagnóstico técnico de la plataforma FER

Pruebas ejecutadas el 15 de noviembre de 2026, hora de Ciudad de México, en la laptop del proyecto.

La [segunda etapa](captura-etapa-2.md) documenta la captura, las sesiones y la prueba con detección facial en ambas herramientas. Las mediciones de este archivo corresponden al diagnóstico inicial.

## Equipo y herramientas disponibles

| Componente | Observación |
| --- | --- |
| Equipo | Lenovo 82KU, Windows 11 Home Single Language x64, compilación 26300 |
| CPU | AMD Ryzen 7 5700U, 8 núcleos y 16 procesadores lógicos |
| RAM | 16 GiB instalados a 3200 MT/s, 13,86 GiB reportados por `Win32_ComputerSystem` |
| GPU | AMD Radeon integrada, controlador 31.0.21912.3005. WMI reporta 2 GiB de memoria del adaptador. |
| Disco | Aproximadamente 128,7 GiB libres en `C:` durante el inventario |
| Herramientas | Python 3.11.10 x64, Node.js 22.19.0, npm 11.12.1 y Git 2.47.1.windows.2 |

El inventario se obtuvo con `py -0p`, los comandos de versión y `Get-CimInstance` para procesador, memoria, vídeo y sistema operativo. `torch.cuda.is_available()` devolvió `False` en la instalación CPU. ONNX Runtime expuso `AzureExecutionProvider` y `CPUExecutionProvider`. El adaptador seleccionó explícitamente `CPUExecutionProvider` y ejecutó un archivo local. DirectML sería una evaluación independiente para Windows y exigiría adaptar y verificar el proveedor. [Proveedores de ONNX Runtime](https://onnxruntime.ai/docs/execution-providers/) · [DirectML](https://onnxruntime.ai/docs/execution-providers/DirectML-ExecutionProvider.html)

## Versiones e instalación verificadas

| Entorno | Dependencias principales observadas |
| --- | --- |
| `.venv-backend` | FastAPI 0.163.1, SQLModel 0.0.50, Uvicorn 0.54.0, SQLite 3.42.0, SQLAlchemy 2.1.8, Pydantic 2.14.3. Pruebas con pytest 9.2.0 y HTTPX2 2.16.0. |
| `.venv-pyfeat` | Py-Feat 2.1.5, PyTorch 2.11.0+cpu, torchvision 0.26.0+cpu, TorchCodec 0.17.0, timm 1.0.31 y XGBoost 3.2.0. |
| `.venv-emotiefflib` | EmotiEffLib 1.1.1, ONNX 1.23.2, ONNX Runtime 1.32.0 y OpenCV 5.0.0.93. |
| Frontend | React 19.2.9, Vite 7.3.8, TypeScript 5.9.3. Pruebas con Playwright Core 1.65.1 y Edge 157.0.4341.60. |

Los dos entornos FER usaron NumPy 2.4.6 y Pillow 13.0.0. Los tres entornos completaron `pip check`. La pareja de wheels CPU de PyTorch y torchvision, obtenida del índice oficial de PyTorch, completó la importación y un producto punto en CPU. También se importaron `feat.Detectorv2`, `torchcodec.decoders.VideoDecoder` y `EmotiEffLibRecognizer`. La decodificación de archivos de vídeo con TorchCodec queda sin probar. `ffmpeg` no apareció en el `PATH`. El flujo de imagen usa Pillow y, más adelante, el navegador se encargará de la reproducción y captura. [Py-Feat en PyPI](https://pypi.org/project/py-feat/2.1.5/) · [Paquetes PyTorch compatibles](https://pytorch.org/get-started/previous-versions/) · [Instalación de TorchCodec](https://github.com/meta-pytorch/torchcodec#installing-torchcodec)

Py-Feat 2.1.5 requiere Python ≥3.11 y `timm` ≥1.0.11. El extra PyTorch de EmotiEffLib 1.1.1 requiere `timm==0.9.*`. La instalación ONNX de EmotiEffLib funciona sin ese extra. La separación permite probar PyTorch para EmotiEffLib en el futuro sin cambiar el entorno de Py-Feat. El diagnóstico deja ONNX como primera opción de EmotiEffLib y PyTorch CPU como ruta inicial de Py-Feat. Una exportación ONNX de Py-Feat quedaría como trabajo adicional de equivalencia de resultados. [Documentación de Py-Feat](https://py-feat.org/pages/models/) · [Opciones de instalación de EmotiEffLib](https://github.com/sb-ai-lab/EmotiEffLib/blob/v1.1.1/emotiefflib/README.md)

## Prueba de entrada compartida

Se utilizó `tests/fixtures/synthetic-face.png`, una ilustración original dibujada con Pillow, de 256 × 256 píxeles. Ambos procesos leyeron el mismo PNG, verificaron su SHA-256 contra el que calculó el coordinador y devolvieron el mismo `frame_id`, timestamp y hash antes de intentar cargar su modelo. La imagen se definió como recorte de prueba para el clasificador de EmotiEffLib. La elección de un detector de rostros para sus fotogramas completos queda pendiente.

- `frame_id` observado `53f0bf09-26a4-4228-acf7-7d9af228d472`.
- Timestamp UTC `2026-11-16T00:29:08.590278+00:00`.
- SHA-256 del PNG `880af4189ff4a02cb55e652a46d095b67c6f8230e81dca5af658c4a1241f5f08`.
- SHA-256 del ONNX `0323ace52ea6dbe9aa4a909d20933f7b8629c3fb41249e338f4316abf2a4828c`.

### EmotiEffLib

El modelo `mbf_va_mtl.onnx` de 8,25 MB se descargó de la revisión `af25e14bafb151bcc285f8c55dd32ee44498dba0`. El worker usa Pillow para decodificar a RGB y EmotiEffLib para redimensionar con OpenCV a 112 × 112, dividir por 255, normalizar por canal con media y desviación 0,5 y convertir a NCHW `float32`. La versión 1.1.1 resuelve pesos por nombre y puede intentar descargarlos. El adaptador sustituye ese resolvedor durante la inicialización en el proceso dedicado para usar exclusivamente el archivo local verificado. [Modelo ONNX en la revisión usada](https://github.com/sb-ai-lab/EmotiEffLib/blob/af25e14bafb151bcc285f8c55dd32ee44498dba0/models/affectnet_emotions/onnx/mbf_va_mtl.onnx) · [Código del reconocedor](https://github.com/sb-ai-lab/EmotiEffLib/blob/v1.1.1/emotiefflib/facial_analysis.py)

| Medición en CPU | Resultado observado |
| --- | ---: |
| Preparación, incluidas importaciones del worker y carga de pesos | 522,69 ms |
| Primera llamada a `predict_emotions` | 26,12 ms |
| Mediana de 30 repeticiones | 5,21 ms |
| p95 de 30 repeticiones, rango más cercano | 5,73 ms |

El modelo se inicializó una vez. Después de la primera llamada hubo cuatro llamadas adicionales de calentamiento. Se midieron las 30 llamadas siguientes, incluido el preprocesamiento interno, con `perf_counter`, ejecutando un worker a la vez. La medición excluye la detección de rostros, la decodificación inicial del PNG, las colas, la cámara y SQLite. La salida sobre el dibujo fue `Fear`. Se conservaron los ocho logits originales, incluido `Contempt`. El modelo también devuelve dos valores auxiliares fuera del vector de emociones. Esta prueba de ejecución no estima exactitud, calibración ni rendimiento de una sesión completa. [Registro JSON y muestras crudas](fer-probe-2026-11-15.json)

### Py-Feat y segunda ejecución con ambas herramientas

Tras recibir autorización, se descargaron 255,42 MB de pesos y se verificaron los tamaños y el SHA-256 de cada archivo contra los metadatos de las revisiones fijadas. Los pesos están en `data/models/`, que Git ignora. El modelo multitarea está publicado para uso de investigación. [Checkpoint multitarea](https://huggingface.co/py-feat/face_multitask_v2/tree/d710b6f48edfed379ba422953ee2f123e250e698) · [Pesos RetinaFace](https://huggingface.co/py-feat/retinaface_r34/tree/15191e03665fbf49e7610a1aee8d643f8a9119ca)

| Archivo local | Tamaño en bytes | SHA-256 |
| --- | ---: | --- |
| `face_multitask_v28.safetensors` | 166 817 452 | `e8bf7fe0a1a3d0612dc01213a3151d0a2fe40b4784881aab94000c4bb287992e` |
| `retinaface_r34.safetensors` | 88 606 408 | `f339890a869284bb39dc16ed6f52acc21d74a73d6e419088697e46ee0b54eaf2` |

Py-Feat decodificó el PNG a un tensor RGB y ejecutó `Detectorv2` en CPU con identidad desactivada. El modelo detectó un rostro con RetinaFace, aplicó el recorte cuadrado de 256 × 256 con relleno y el preprocesamiento para la entrada de 224 × 224. La etiqueta original fue `Surprise`. Se conservaron las siete puntuaciones de la capa softmax. Los estados `no_face` y `multiple_faces` están contemplados en el adaptador y quedan por verificar con otros casos. [Implementación de Detectorv2](https://github.com/cosanlab/py-feat/blob/v2.1.5/feat/detector_v2.py) · [Preprocesamiento y puntuaciones](https://github.com/cosanlab/py-feat/blob/v2.1.5/feat/multitask/inference.py)

Los dos workers terminaron con estado `ok` y confirmaron el mismo SHA-256 del PNG de la prueba inicial, el `frame_id` `4bb68376-8b57-47ae-ae3e-bb05b8348369` y el timestamp `2026-11-16T00:38:36.887759+00:00`. Se ejecutaron en serie con el mismo protocolo de una primera llamada, cuatro llamadas adicionales de calentamiento y 30 repeticiones medidas por herramienta. [Registro JSON de la segunda ejecución](fer-probe-completo-2026-11-15.json)

| Medición en CPU | Py-Feat | EmotiEffLib |
| --- | ---: | ---: |
| Preparación con importaciones de inferencia y carga de pesos | 7 500,54 ms | 361,73 ms |
| Primera llamada | 564,57 ms | 6,99 ms |
| Mediana de las 30 repeticiones | 377,32 ms | 5,01 ms |
| p95, rango más cercano | 395,44 ms | 5,45 ms |
| Etiqueta original | `Surprise` | `Fear` |

La latencia de Py-Feat incluye detección facial, recorte y clasificación. La de EmotiEffLib mide la clasificación a partir del recorte predefinido y su preprocesamiento interno. Las puntuaciones corresponden a salidas softmax y logits, respectivamente. Los tiempos caracterizan estas etapas sobre un único PNG y las etiquetas describen la respuesta de los modelos al dibujo. Quedan por medir la tasa sostenida y las pérdidas durante captura concurrente.

## Verificación del prototipo

- `python -m pytest -q` aprobó 4 pruebas. Cubren salud de la API, creación de las siete tablas y claves foráneas SQLite, respuesta 503 por fallo de base de datos, identidad de entrada y rechazo de bytes alterados.
- `npm.cmd --prefix frontend run build` completó TypeScript y el bundle de Vite.
- `npm.cmd --prefix frontend test` aprobó 2 pruebas en Microsoft Edge. La primera usa el endpoint real a través de Vite y comprueba bienvenida y navegación. La segunda verifica el ancho de 360 px y la transición desde un 503 simulado hasta la respuesta real de FastAPI tras reintentar. La revisión visual se hizo a 1366 y 360 px.
- `GET /api/health` devolvió `200` con `{"status":"ok","database":"ok"}` tanto directo en el puerto 8000 como a través del puerto 5173. El `.gitignore` excluyó SQLite, pesos, entornos y `dist/`. Git se inicializó localmente en `main`, sin remoto.

## Siguiente fase

1. Definir el detector o recorte para EmotiEffLib. Añadir entradas sintéticas sin rostro y con varios rostros para verificar cómo quedan registrados esos casos.
2. Medir latencia y tasa sostenida de ambos pipelines completos en simultáneo a la resolución prevista. Con los tiempos actuales de Py-Feat, el piloto debe incluir un muestreo a frecuencia reducida que entregue los mismos fotogramas a ambos workers.
3. Implementar sesiones, consentimiento, estímulos, captura y envío pareado, persistencia de predicciones y cuestionario. Si el piloto necesita procesamiento diferido, definir primero una política de consentimiento y retención de cualquier copia temporal.
