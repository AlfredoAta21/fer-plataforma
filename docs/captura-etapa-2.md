# Captura y evaluación FER · Etapa 2

La [adaptación visual 2.7–2.9](https://github.com/AlfredoAta21/fer-plataforma/blob/b8d8b39e8056cd07be4584c50603c2e641863463/docs/adaptacion-actividades-2.7-2.9.md) separó la vista previa del participante de la captura e inferencia del panel técnico. Este informe conserva las medidas y el flujo de la etapa en que se obtuvieron.

## Sesión, consentimiento y captura

El flujo comienza en **Preparar sesión**. Registra un código pseudónimo, una aceptación explícita, la versión de consentimiento `piloto-2026-11-16` y la hora UTC del servidor. Los códigos se normalizan a mayúsculas. Cada inicio crea una sesión, aun cuando el código ya existe. La cámara se solicita con `getUserMedia` al pulsar **Iniciar captura**, después de registrar el consentimiento. Se pide video sin audio y se liberan las pistas al detener, finalizar, cambiar de sección mediante la navegación, ocultar la pestaña o salir de la página. [Requisitos de acceso a cámara del navegador](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia)

La captura toma un fotograma como máximo cada 2 segundos, mantiene la relación de aspecto y ajusta el tamaño a un máximo de 640 × 480. Codifica una sola vez en PNG y calcula SHA-256 sobre esos bytes. Esa imagen PNG es el original de trabajo que comparten los dos adaptadores. El navegador asigna el UUID y el timestamp UTC. Un intervalo planificado que transcurre mientras el envío anterior sigue activo o el vídeo no está disponible incrementa `skipped_samples`. Los fotogramas cuyo registro no se pudo confirmar incrementan `unconfirmed_samples`. Estos dos contadores del navegador se guardan al cerrar la sesión desde la interfaz. Un cierre abrupto libera la cámara, pero puede dejar la sesión abierta y los contadores sin volcar.

La API valida el PNG, sus dimensiones, la huella y el consentimiento. Los dos workers reciben el mismo PNG en memoria mediante tuberías privadas y recalculan el hash antes de decodificarlo. Un resultado se acepta si coinciden herramienta, ID, SHA-256 y timestamp. Un único fotograma en curso ocupa el coordinador global. Si llegan otros al mismo tiempo, cada uno queda registrado como `dropped_busy` para ambas bibliotecas. Las inferencias de una pareja se ejecutan en paralelo y se registran cuando las dos tienen un resultado o error. Los procesos calientan sus modelos en el primer uso y los reutilizan. Si un proceso termina o pasan 45 segundos sin respuesta, se registra su error y se podrá volver a iniciar en el siguiente fotograma. Los metadatos de los pendientes se convierten a error si el servidor debe recuperarse de una interrupción.

SQLite enlaza participante, sesión, fotograma y predicciones. La presentación del estímulo es opcional en el piloto. Las predicciones conservan el modelo, el conteo de rostros, el estado, la etiqueta y el vector de puntuaciones tal como los devuelve la biblioteca, las transformaciones, las duraciones y los errores. En casos sin un único rostro utilizable, las puntuaciones quedan nulas. Los PNG y recortes se procesan en memoria. Esta etapa usa clientes y servicios locales, sin procesamiento diferido ni retención de imágenes faciales.

## Opciones de detección facial

| Opción | Observación e implicación |
| --- | --- |
| **YuNet mediante `FaceDetectorYN`** | Opción provisional de EmotiEffLib. En la prueba local detectó 0, 1 y 2 rostros en las tres composiciones. Usa un modelo ONNX pequeño y permite ajustar el umbral y el NMS. Diferencias con RetinaFace en el recorte o en qué fotogramas se pueden clasificar forman parte de la comparación entre pipelines. |
| **Cascada Haar frontal** | Alternativa clásica sin red profunda. El esquema frontal requiere verificar el comportamiento con variaciones de pose y calidad. La compilación instalada de OpenCV 5.0.0 no expuso `cv2.CascadeClassifier`; este detector queda sin medir en ese entorno. |
| **RetinaFace compartido** | Reutilizar localizaciones de Py-Feat permitiría analizar cuánto cambian los resultados con una detección común. Introduciría una dependencia entre pipelines y mediría un escenario metodológico distinto; queda pendiente como comparación controlada. |

Fuentes de implementación y alternativas. [YuNet y OpenCV](https://docs.opencv.org/4.x/d0/dd4/tutorial_dnn_face.html) · [Cascadas de OpenCV](https://docs.opencv.org/4.x/db/d28/tutorial_cascade_classifier.html) · [Detectorv2](https://github.com/cosanlab/py-feat/blob/v2.1.5/feat/detector_v2.py) · [Clasificador de EmotiEffLib](https://github.com/sb-ai-lab/EmotiEffLib/blob/v1.1.1/emotiefflib/facial_analysis.py)

YuNet usa el ONNX `face_detection_yunet_2023mar.onnx` de 232 589 bytes, revisión `f12e12798e8314f7c074a6656816c048dcc95b7a`, SHA-256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`, verificado frente al puntero LFS. El worker valida la huella antes de cargarlo y emplea OpenCV 5.0.0.93. Convierte RGB a BGR para detectar al tamaño original, con umbral de confianza 0,70, NMS 0,30 y `topK=5000`. Con un rostro recorta un cuadrado RGB centrado de lado 1,2 veces el lado mayor de la caja, con relleno negro si sale del marco y sin alineación por puntos. EmotiEffLib sigue aplicando su propio preprocesamiento para 112 × 112 y devuelve los ocho logits originales. Py-Feat conserva RetinaFace R34, su recorte interno y los siete valores softmax. Los logits y las salidas softmax no se tratan como probabilidades calibradas. [Pesos de YuNet](https://github.com/opencv/opencv_zoo/tree/f12e12798e8314f7c074a6656816c048dcc95b7a/models/face_detection_yunet)

## Cómo leer las medidas

- `capture_ms` mide desde la selección en navegador hasta la codificación PNG y el cálculo de SHA-256. `receive_ms` cubre lectura, validación de la huella y comprobación del PNG en el backend.
- `detection_ms` mide YuNet y su conversión de color en EmotiEffLib, o `detect_faces` de Py-Feat, que también prepara los recortes. `classification_ms` mide `predict_emotions` con su preprocesamiento en EmotiEffLib, o `forward` completo en Py-Feat, que además ejecuta otras salidas de su red multitarea. Py-Feat puede ejecutar `forward` incluso si el resultado final queda `no_face` o `multiple_faces`. El campo `decode_ms` mide la decodificación a tensores o píxeles dentro de cada worker.
- `worker_ms` es la ida y vuelta desde el coordinador, `execution_ms` es el tiempo medido dentro del proceso y `ipc_ms` es la diferencia. El primer viaje puede incluir el arranque del proceso. `setup_ms` mide la carga inicial de los modelos. `persistence_ms` mide las dos transacciones de escritura y la preparación de la respuesta. `request_ms` es el tiempo total del cliente ASGI de la prueba sintética y excluye la red HTTP real.

## Pruebas y resultados del 16 de noviembre de 2026

Se ejecutaron los dos workers en CPU con la laptop Lenovo Ryzen 7 5700U del diagnóstico inicial. Se utilizaron PNG de 640 × 480 derivados de la ilustración sintética del proyecto. Ambas bibliotecas devolvieron `no_face`, `ok` y `multiple_faces` para las composiciones con cero, uno y dos rostros, respectivamente. El coordinador verificó la identidad del PNG en cada respuesta y SQLite guardó las dos predicciones vinculadas al mismo fotograma. [Resultados y muestras en JSON](captura-etapa-2-resultados.json)

| Intervalo ofrecido con modelos cargados | Oportunidades | Pares completos | Omitidos en el cliente | Mediana total | p95 total |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1,5 s | 12 | 7 | 5 | 1 588,68 ms | 1 731,98 ms |
| 2 s | 12 | 12 | 0 | 1 512,87 ms | 1 647,88 ms |

El intervalo del piloto se ajustó a 2 segundos después de observar pérdidas a 1,5 segundos. El ensayo a 2 segundos procesó los 12 pares en 23,47 segundos. En cada ráfaga de seis solicitudes se procesó una pareja y se registraron cinco fotogramas `dropped_busy`, con cero predicciones para esos fotogramas. El arranque en frío de la prueba a 2 segundos tomó 14,20 s para la primera solicitud. El p95 usa rango más cercano y describe solo las repeticiones de esta prueba.

| Medianas de las etapas, ensayo a 2 s | Py-Feat | EmotiEffLib |
| --- | ---: | ---: |
| Detección | 1 067,21 ms | 30,80 ms |
| Clasificación / `forward` | 355,40 ms | 11,73 ms |
| Decodificación en el worker | 4,10 ms | 4,55 ms |
| Sobrecarga aproximada de comunicación con el worker | 0,72 ms | 1,19 ms |

La recepción y validación del PNG en el backend tuvo una mediana de 0,26 ms y la persistencia de 63,78 ms. La prueba separada con cámara sintética de Microsoft Edge y HTTP local verificó que registrar el consentimiento deja la cámara apagada, que el botón explícito activa vídeo sin audio y que las pistas se cierran al detener o salir de la sección. En la toma guardada del arranque en frío, cuando aún se usaban intervalos de 1,5 s, se midieron 80,30 ms para captura, codificación y hash, y 24,10 ms para recepción y validación. El cierre registró 10 oportunidades omitidas durante ese arranque. Se volvió a ejecutar el flujo de navegador con el intervalo de 2 segundos. La webcam física queda por verificar en una sesión local autorizada.

Pasaron ocho pruebas de Python, incluidas la migración de la base anterior, el rechazo de entradas alteradas, la saturación, el registro del error de un worker junto con el resultado del otro y la recuperación de un proceso que termina. Pasaron tres pruebas de navegador y la compilación del frontend. También se reprodujo la prueba FER de la etapa anterior. Durante la instalación, el `pip` incluido en Python requirió `--use-feature=truststore` para validar el certificado con el almacén de Windows. SQLModel requirió timestamps con zona horaria al escribir, por lo que se normalizan y almacenan en UTC.

## Antes de recolectar datos

Define si el objetivo es comparar los pipelines completos con detectores propios o comparar clasificadores con una región facial común. Prueba pose, iluminación y oclusiones antes de fijar detector, umbral y recorte. La sesión sintética solo verifica el funcionamiento y sirve para dimensionar el piloto. La versión de consentimiento en la interfaz documenta esa prueba técnica y debe revisarse junto con el protocolo de información, retención y eliminación antes del uso con participantes. Los estímulos y el autoinforme siguen pendientes.
