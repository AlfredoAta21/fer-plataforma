# Procesamiento diferido de fotogramas en Estudio FER

## Diagnóstico inicial y Git

La rama local de captura y la rama publicada `origin/feature/captura-almacenamiento-diferido` coincidían en `22c577d`. La rama `feature/procesamiento-diferido-fer` parte de esa revisión. `docs/cierre-actividad-2.9.md` ya estaba sin seguimiento. El incremento se prepara para publicación en esta misma rama, sin fusionarlo con main.

El diagnóstico de captura guarda PNG y metadatos en `deferred_frame`. `deferred_capture` registra la fuente y el cierre. El coordinador de captura inmediata ejecuta dos workers en paralelo. El nuevo CLI reutiliza su clase `Worker`, su protocolo local, los adaptadores y `SharedFrame`. Prepara primero Py-Feat, recorre el manifiesto y cierra ese worker antes de iniciar EmotiEffLib. El panel original, las pantallas del participante, la captura inmediata y la interfaz del diagnóstico se verifican con las suites existentes.

La revisión final de solo lectura de la sesión 2 y la ejecución 1 confirmó 59 PNG almacenados de 60 oportunidades, con omisión de la secuencia 56. Los SHA-256 de los 59 archivos coinciden con SQLite y el manifiesto. Hay 118 resultados vigentes, 59 por herramienta, con UUID, timestamp UTC y SHA-256 confirmados; no hay duplicados, errores ni resultados pendientes. SQLite devolvió integridad correcta y cero infracciones de claves foráneas. Los bytes de la base permanecieron iguales antes y después de la revisión. No se ejecutaron modelos ni se modificaron imágenes o registros.

El tesista confirmó personalmente el funcionamiento del procesamiento diferido mediante Py-Feat y EmotiEffLib y el funcionamiento y la presentación de la nueva interfaz de consulta. Esta confirmación personal se distingue de las pruebas automatizadas previas. La presentación definitiva de resultados, la homologación de etiquetas y la política de conservación de imágenes quedan pendientes de revisión con el director.

Los 960 fotogramas del benchmark anterior corresponden a bases temporales; sus mediciones se conservan.

## Arquitectura y SQLite

El CLI solo admite sesiones finalizadas con el consentimiento técnico correspondiente a su fuente. Cada ejecución fija un manifiesto ordenado por secuencia con UUID, timestamp UTC, SHA-256, ruta relativa, tamaño y dimensiones. El manifiesto tiene su propia huella. En cada intento se compara la fila de captura con el manifiesto, se confina la ruta al almacén, se leen los bytes y se comprueban SHA-256, formato PNG y dimensiones. Se envían esos mismos bytes por los pipes de los workers, que confirman UUID, timestamp y SHA-256. Los archivos faltantes, alterados o ilegibles quedan con un error de integridad y sin salida emocional.

| Tabla aditiva | Datos |
| --- | --- |
| `processing_run` | Sesión, fuente, estado, huella del manifiesto, procedencia, historial de etapas, plan de reintentos y tiempos. |
| `processing_input` | Metadatos fijos de cada entrada. Referencia directa a `deferred_frame` y secuencia única por ejecución. |
| `processing_result` | Una fila por ejecución, fotograma y herramienta. Indica el último intento. |
| `processing_attempt` | Intentos con identidad confirmada, estado, regiones, conteo, etiqueta y vector originales, transformaciones, fecha, tiempos y errores. |

La ampliación se aplica al iniciar una orden de escritura. `list`, `frames`, `verify` y `status` usan SQLite en modo de solo lectura. Los estados `stored` y `pending` de la fila original describen el estado inicial de captura. El estado posterior se consulta por ejecución. Cada `start` crea un registro independiente. Los resultados y reintentos se vinculan a la captura diferida mediante claves foráneas. Las tablas de inferencia inmediata se mantienen separadas.

### Herramientas y procedencia

| Herramienta | Entorno local verificado | Configuración y salida |
| --- | --- | --- |
| Py-Feat 2.1.5 | PyTorch 2.11.0+cpu y torchvision 0.26.0+cpu | Detectorv2 con RetinaFace ResNet-34 y `face_multitask_v28`. Usa las transformaciones existentes y conserva las siete clases y sus puntuaciones softmax. |
| EmotiEffLib 1.1.1 | ONNX Runtime 1.32.0 y OpenCV 5.0.0.93 | YuNet 2023mar y `mbf_va_mtl`. Usa el recorte y normalización existentes. Conserva los ocho logits, incluida `Contempt`. |

La procedencia registra los SHA-256 verificados de los pesos, las versiones, la plataforma, los modelos, las transformaciones y una huella de los archivos de código. El commit identifica la revisión base y la huella registra los cambios locales ejecutados. Las etiquetas y vectores permanecen en sus espacios de salida originales. `no_face` y `multiple_faces` conservan conteo y regiones cuando están disponibles. Las mediciones de esta etapa carecen de una referencia de emoción para evaluar exactitud.

### Recuperación

- Los estados de ejecución son `pending`, `running`, `completed`, `completed_with_errors` e `interrupted`. Cada resultado se confirma al terminar el fotograma. El resumen distingue pares terminales, pares sin errores y pares con dos vectores emocionales válidos.
- `resume` conserva el manifiesto y retoma las combinaciones de UUID y herramienta pendientes. Los intentos nuevos validan el archivo contra la huella original. Para volver a auditar también los originales ya procesados, usa `verify` sobre la sesión.
- `retry-errors` crea un plan con los errores terminales de una ejecución terminada. Conserva sus filas históricas y añade intentos. Si se interrumpe el reintento, `resume` continúa el mismo plan sin repetir los intentos que ya se confirmaron.
- Un bloqueo del sistema operativo impide dos escritores de procesamiento para la misma base. Tras una caída abrupta, `status` detecta el bloqueo ausente. La siguiente orden de escritura consolida el estado interrumpido. Si cambian el código, el entorno o los pesos, el CLI exige una ejecución nueva.
- Para una medición aislada, cierra otros procesos de inferencia. El bloqueo se aplica por base SQLite. Ante una caída abrupta, el sistema puede tardar en cerrar el worker que aún atendía una solicitud. Los tiempos de una etapa así interrumpida pueden quedar parciales.

## Comandos en PowerShell

Desde la raíz del proyecto, usa el entorno existente. El CLI abre por defecto el almacén habitual junto al proyecto. `--database` y `--images` admiten rutas absolutas externas para pruebas. Las opciones generales preceden al subcomando. `--json` escribe el resumen estructurado en la salida estándar. El progreso aparece en la salida de diagnóstico.

```powershell
$pythonFER = '.\.venv-backend\Scripts\python.exe'
& $pythonFER -m backend.app.process_deferred list
$sesion = Read-Host 'Identificador de una sesión sintética finalizada'
& $pythonFER -m backend.app.process_deferred frames $sesion
& $pythonFER -m backend.app.process_deferred verify $sesion
& $pythonFER -m backend.app.process_deferred start $sesion
```

`verify` devuelve código `2` si detecta archivos con problemas. Si se inicia una ejecución con ese conjunto, los archivos rechazados se registran como errores. `start` imprime el identificador de la ejecución al comenzar.

```powershell
$ejecucion = Read-Host 'Identificador de la ejecución'
& $pythonFER -m backend.app.process_deferred status $ejecucion
& $pythonFER -m backend.app.process_deferred resume $ejecucion
& $pythonFER -m backend.app.process_deferred retry-errors $ejecucion
```

### Prueba personal de webcam

Usa `list` para identificar tu propia sesión y confirma su cantidad de fotogramas. `verify` audita el almacén sin ejecutar los modelos.

```powershell
$sesionWebcam = Read-Host 'Identificador confirmado de tu sesión personal'
& $pythonFER -m backend.app.process_deferred verify $sesionWebcam
```

Después de revisar la auditoría, autoriza el procesamiento local de tu sesión técnica personal con este comando.

```powershell
& $pythonFER -m backend.app.process_deferred start $sesionWebcam --authorize-webcam
```

Añade `--authorize-webcam` también a `resume` o `retry-errors` si quieres continuar esa ejecución. El diagnóstico conserva los PNG y resultados en el equipo. La política definitiva de acceso, conservación y eliminación queda pendiente de acordar con el director.

## Medición reproducible

La prueba usa composiciones sintéticas existentes de 640 × 480, SQLite temporal y CPU local. Incluye cero, uno y dos rostros, posiciones laterales y, en la prueba pequeña, un PNG faltante y uno alterado. Los tamaños se ensayan en orden con una ejecución independiente por tamaño.

```powershell
.\.venv-backend\Scripts\python.exe -m tests.deferred_processing_probe --output data/procesamiento-diferido-fer-medicion.json
```

El equipo usa Windows 11, AMD Ryzen 7 5700U con 16 procesadores lógicos, 13,86 GiB de RAM visibles y disco local NTFS. La inicialización y el calentamiento proceden de la preparación del worker. La lectura y validación corresponden al CLI. `decode_ms` mide la decodificación dentro del adaptador. La inferencia de Py-Feat incluye Detectorv2, detección y recorte. Su clasificación mide el `forward` multitarea. La inferencia de EmotiEffLib incluye YuNet y, con un rostro válido, el recorte y el reconocimiento. Su clasificación incluye el preprocesamiento al invocar el reconocedor. `ipc_ms` aproxima la comunicación como la latencia del worker menos su tiempo interno. La persistencia mide la transacción que confirma el resultado. Se anota después del commit. Una caída entre commits puede dejar el resultado disponible con su medición de persistencia ausente. El tiempo de etapa incluye la carga, el calentamiento y el cierre.

Los recursos se muestrean cada segundo sobre los procesos del worker. RSS representa la memoria residente agregada y CPU se normaliza por los procesadores lógicos. Los máximos son picos muestreados. Las pruebas cortas pueden tener pocas observaciones, especialmente en EmotiEffLib.

## Resultados medidos

| Seleccionados por herramienta | Herramienta | Procesados | Pendientes | `ok` | `no_face` | `multiple_faces` | `error` | Inicio / calentamiento | Etapa total | FPS de etapa |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| 7 | Py-Feat | 5 | 0 | 3 | 1 | 1 | 2 | 7,21 / 1,63 s | 13,37 s | 0,37 |
| 7 | EmotiEffLib | 5 | 0 | 3 | 1 | 1 | 2 | 0,40 / 0,04 s | 0,76 s | 6,55 |
| 60 | Py-Feat | 60 | 0 | 36 | 12 | 12 | 0 | 7,34 / 1,68 s | 61,02 s | 0,98 |
| 60 | EmotiEffLib | 60 | 0 | 36 | 12 | 12 | 0 | 0,40 / 0,04 s | 2,44 s | 24,54 |
| 300 | Py-Feat | 300 | 0 | 180 | 60 | 60 | 0 | 7,62 / 1,63 s | 269,82 s | 1,11 |
| 300 | EmotiEffLib | 300 | 0 | 180 | 60 | 60 | 0 | 0,41 / 0,04 s | 10,12 s | 29,65 |

Procesados cuenta `ok`, `no_face` y `multiple_faces`. Los errores también son terminales. El ensayo de 7 terminó en 14,15 s con 7 pares terminales, 5 entradas confirmadas por ambos workers y 3 pares emocionales utilizables. Los ensayos de 60 y 300 tardaron 63,47 s y 279,95 s, respectivamente. Todas sus entradas se verificaron por UUID, UTC y SHA-256. Produjeron 36 y 180 pares emocionales utilizables. Se verificaron los originales después de cada ensayo, incluidas las incidencias intencionales del conjunto pequeño. SQLite devolvió `ok` y las tablas de inferencia inmediata quedaron vacías.

| Tamaño | Herramienta | Inferencia media | Mediana | P95 | Mín. | Máx. |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 7 | Py-Feat | 847,08 ms | 800,29 ms | 1 036,36 ms | 796,41 ms | 1 036,36 ms |
| 7 | EmotiEffLib | 16,64 ms | 19,12 ms | 19,64 ms | 12,06 ms | 19,64 ms |
| 60 | Py-Feat | 837,86 ms | 801,84 ms | 995,99 ms | 785,35 ms | 1 008,72 ms |
| 60 | EmotiEffLib | 16,75 ms | 18,24 ms | 20,42 ms | 12,20 ms | 21,68 ms |
| 300 | Py-Feat | 843,23 ms | 798,19 ms | 992,29 ms | 782,85 ms | 1 270,01 ms |
| 300 | EmotiEffLib | 16,59 ms | 18,12 ms | 20,23 ms | 12,12 ms | 23,50 ms |

En 300 PNG, la mediana de CPU de los procesos muestreados fue 6,07 % para Py-Feat y 57,44 % para EmotiEffLib. Los máximos muestreados de RSS fueron 821,45 y 139,20 MiB, respectivamente. El JSON contiene las distribuciones por fase y la huella que corresponde a esas mediciones. Después se añadió la consulta de solo lectura `frames` y se repitió la prueba de 7 con el CLI final. Produjo los mismos cinco pares de entradas confirmadas y dos errores de integridad por herramienta. El JSON identifica por separado esa validación. [Mediciones y auditoría sintéticas](procesamiento-diferido-fer-resultados.json).

## Regresiones y aceptación

| Verificación | Resultado |
| --- | --- |
| `python -m pytest -q` | 37 pruebas aprobadas. Las nuevas pruebas verifican orden, integridad, bloqueo entre procesos, configuración fijada, reanudación, reintentos, separación de ejecuciones y autorización de webcam. |
| `npm.cmd --prefix frontend test` | 10 pruebas aprobadas en la repetición con SQLite temporal. Incluyen identificación y preparación, captura inmediata, ambas inferencias y cajas faciales. |
| `node --test tests/deferred_browser.test.mjs` | 7 pruebas aprobadas con video sintético y pistas de cámara simuladas. |
| `node tests/deferred_benchmark.mjs --minutes 1` | La repetición aislada en una base nueva guardó 60 de 60 PNG, con cero omisiones y errores y un intervalo medio de 999,78 ms. |
| `python -m tests.fer_probe` y `python -m tests.stage2_probe` | Ambos diagnósticos FER existentes finalizaron correctamente con pesos locales y entradas sintéticas. |
| `npm.cmd --prefix frontend run build` y `python -m pip check` | Compilación de producción correcta. La verificación de dependencias pasó en el entorno del backend y en los dos entornos FER. |

La primera regresión de navegador coincidió con una pausa de más de diez minutos observada en los temporizadores. Una prueba del frontend agotó su espera y la medición de captura registró 32 omisiones por retraso del temporizador. Ambas pasadas se repitieron. La revisión de Git confirmó que las interfaces, los workers y la API de inferencia inmediata conservan el contenido del commit base.

| Criterio | Estado |
| --- | --- |
| Selección, manifiesto fijo, integridad y orden | Cumplido mediante CLI con sesiones sintéticas y verificación de las entradas por ambos workers. |
| Persistencia, estados originales, procedencia y rendimiento | Cumplido en lotes de 7, 60 y 300. Los dos archivos inválidos del primer lote quedaron registrados como errores. |
| Interrupción, concurrencia y reintento | Cumplido en pruebas automatizadas con interrupciones inyectadas y bloqueo entre procesos. |
| Sesión personal | Sesión 2 y ejecución 1 verificadas en solo lectura: 59 PNG íntegros y 118 resultados vigentes, sin errores ni pendientes. Confirmación personal del tesista recibida. |
| Retención y evaluación independiente de emociones | Pendientes para etapas posteriores. |

## Archivos del incremento

- CLI y lógica de procesamiento en `backend/app/process_deferred.py`, `backend/app/services/deferred_processing.py` y `backend/app/services/processing_inputs.py`.
- Tablas y bloqueo SQLite en `backend/app/models/deferred_processing.py` y `backend/app/database/deferred_processing.py`.
- Pruebas y medición en `tests/test_deferred_processing.py` y `tests/deferred_processing_probe.py`.
- Procedimiento y resultados sintéticos en `README.md`, este informe y `docs/procesamiento-diferido-fer-resultados.json`.

## Cierre de validación

Se reutilizan las 63 pruebas automatizadas previamente aprobadas: 43 de backend, 10 del frontend original, 7 del diagnóstico de captura y 3 de consulta de resultados. No se repitieron las suites ni los benchmarks en este cierre, que solo modifica documentación. Las cifras de regresiones anteriores se conservan con su alcance histórico.

El tesista confirmó personalmente el funcionamiento del procesamiento diferido mediante Py-Feat y EmotiEffLib y el funcionamiento y la presentación de la nueva interfaz de consulta. Esta confirmación personal se distingue de las pruebas automatizadas previas. La presentación definitiva de resultados, la homologación de etiquetas y la política de conservación de imágenes quedan pendientes de revisión con el director.
