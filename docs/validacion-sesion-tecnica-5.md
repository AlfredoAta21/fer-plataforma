# Validación de la sesión técnica 5 — Estudio FER

Fecha de revisión definitiva: 22 de noviembre de 2026.

**Resultado definitivo:** la sesión 5 está finalizada en la base de datos. `ended_at` está registrado y los contadores de seleccionados, enviados, recibidos y pares completos valen 147. Se verificaron 147 fotogramas, 294 predicciones y 147 pares completos, sin registros pendientes, duplicados ni errores de procesamiento. Los contadores de omisiones y envíos sin confirmar valen cero.

**Contexto de la revisión anterior:** el primer informe se generó antes de que el usuario presionara **Finalizar sesión**, cuando existían 144 fotogramas. En ese momento, `ended_at` y los cuatro contadores principales estaban vacíos porque la sesión todavía no se había finalizado. Esa observación describía un estado provisional y no demostraba un fallo del cierre. La presente revisión reemplaza las conclusiones provisionales y actualiza los resultados con los 147 fotogramas definitivos.

| Comprobación | Revisión anterior, antes de finalizar | Revisión definitiva, después de finalizar |
| --- | --- | --- |
| Fotogramas / predicciones | 144 / 288 | 147 / 294 |
| `ended_at` | `NULL` | Fecha y hora persistidas |
| Seleccionados / enviados / recibidos / pares completos | Los cuatro en `NULL` | Los cuatro en 147 |
| Estado administrativo | Activa, sin cierre todavía | Finalizada |

Este informe contiene únicamente resultados agregados de la prueba técnica solicitada. No incluye imágenes, recortes, coordenadas faciales, códigos de participantes, identificadores individuales de fotogramas, hashes de imágenes, vectores individuales ni datos de identificación personal. No se consultó la tabla de participantes.

## 1. Localización y alcance de la sesión

Se localizó `study_session.id = 5` en la base local `data/study.sqlite3`. La combinación definitiva de 147 fotogramas, intervalo declarado de 2000 ms y dimensiones de 640 × 480 coincide con la prueba descrita. Que la fuente fue la cámara física de la laptop es información proporcionada por el usuario; SQLite no conserva la identidad del dispositivo ni permite certificar ese origen.

La revisión se realizó con `sqlite3` de Python, conexión URI `mode=ro`, `PRAGMA query_only=ON` y una transacción de lectura para obtener una vista consistente. No se ejecutó el arranque de la aplicación sobre esta base ni se invocaron rutas de escritura. No se accedió a imágenes de la sesión ni se volvió a ejecutar inferencia. No se modificaron datos experimentales, modelos, código de la plataforma ni configuración. Además, el SHA-256 del archivo SQLite antes y después de la consulta fue idéntico; ese hash de control no se incluye en el informe.

| Comprobación | Resultado |
| --- | --- |
| Sesión localizada | `id = 5` |
| Consentimiento registrado | Sí; versión `piloto-2026-11-16-r2` |
| Dimensiones persistidas | 640 × 480 en los 147 fotogramas |
| Intervalo declarado persistido | 2000 ms en los 147 fotogramas |
| Fecha y hora de finalización (`ended_at`, UTC) | `2026-11-22 19:39:45.849351` |
| Finalización en America/Mexico_City | `2026-11-22 13:39:45.849351 -06:00` |
| Ventana entre primera y última captura | 1356,933 s; 22 min 36,933 s |
| Tiempo desde creación de la sesión hasta el último procesamiento | 1377,576 s; 22 min 57,576 s |
| Tiempo desde creación hasta primera captura | 19,589 s |
| Duración administrativa, desde creación hasta cierre | 1379,163 s; 22 min 59,163 s |
| Tiempo desde el último procesamiento hasta el cierre | 1,587 s |

SQLite guarda estas fechas sin sufijo de zona horaria; se interpretan como UTC conforme a `utc_now()` y a la normalización implementada por el backend. La hora local se obtuvo con la zona de México del sistema operativo.

Los 146 intervalos observados entre capturas tuvieron mediana de 2000 ms, P95 de 2011,50 ms, mínimo de 1984 ms y máximo de 1066947 ms. La secuencia contiene un tramo inicial de 144 fotogramas en 285,984 s, una separación de 1066,947 s (17 min 46,947 s) y tres fotogramas adicionales en 4,002 s. Es la única separación superior a tres segundos.

**La duración administrativa final no representa captura continua durante casi 23 minutos.** La referencia inicial de aproximadamente cinco minutos corresponde al tramo de 144 fotogramas revisado antes del cierre. La base no documenta la causa de la separación; no se atribuye a pérdidas ni se infieren omisiones a partir del intervalo nominal.

## 2. Fotogramas, predicciones, frame_id y SHA-256

| Comprobación | Resultado |
| --- | ---: |
| Fotogramas de la sesión | 147 |
| Identificadores de fotograma distintos | 147 |
| Predicciones asociadas | 294 |
| Predicciones de Py-Feat | 147 |
| Predicciones de EmotiEffLib | 147 |
| Fotogramas con exactamente dos predicciones, una de cada herramienta | 147 |
| Duplicados de la combinación `(frame_id, tool)` | 0 |
| Fotogramas con estado `complete` | 147 |
| SHA-256 con formato válido: 64 caracteres hexadecimales minúsculos | 147 |
| SHA-256 distintos | 147 |
| Resultado de `PRAGMA integrity_check` | `ok` |
| Infracciones de `PRAGMA foreign_key_check` en la base | 0 |

El pareo se verificó mediante `prediction.frame_id = frame.id`, filtrando `frame.session_id = 5` y comprobando el conjunto de herramientas de cada fotograma. La clave foránea está declarada en SQLite. Las dos predicciones de cada par remiten a la misma fila de `frame` y, por esa relación, al mismo `frame.sha256`.

**Alcance de la verificación del hash:** `prediction` no tiene un SHA-256 independiente ni un registro persistido del acuse criptográfico de cada worker. La revisión confirma la asociación relacional y el formato de los hashes almacenados; no demuestra por sí sola, retrospectivamente, la identidad de los bytes procesados por ambos workers.

El código actual implementa las siguientes garantías durante el procesamiento:

1. `SharedFrame.from_bytes` calcula SHA-256 de los bytes recibidos y comprueba el hash esperado.
2. `Coordinator.predict` construye un único paquete con `frame_id`, timestamp, SHA-256 y bytes originales para ambas herramientas.
3. Cada worker reconstruye `SharedFrame` y verifica el hash antes de decodificar la imagen.
4. `Worker.predict` exige que la respuesta confirme el mismo identificador, hash y timestamp; una discrepancia produce un error.

Las 294 predicciones almacenadas están en `ok`, lo que es compatible con esos controles. No se consultaron bytes originales para recalcular sus hashes, y no hay una versión del código asociada a la sesión que permita certificar retrospectivamente que el proceso usó exactamente el código revisado.

## 3. Tiempos de inferencia de toda la sesión

Se recalcularon los resultados con los 147 valores definitivos de `prediction.inference_ms` de cada herramienta, incluyendo los tres fotogramas adicionales. No hubo valores ausentes, negativos o no finitos. No se descartaron primeros registros, valores extremos ni tramos de la sesión.

| Herramienta | n | Mediana (ms) | Percentil 95 (ms) | Mínimo (ms) | Máximo (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Py-Feat | 147 | 865,95 | 1446,04 | 844,14 | 1513,54 |
| EmotiEffLib | 147 | 27,12 | 67,84 | 23,38 | 87,04 |

La mediana es el valor de la posición 74 de la serie ordenada. El P95 usa interpolación lineal inclusiva: para índices desde cero, `h = (n - 1) * 0.95` y se interpola entre `floor(h)` y `ceil(h)`. Con 147 valores, equivale a `0.30 * x_139 + 0.70 * x_140`, con posiciones desde uno. Se contrastaron la fórmula de interpolación y `statistics.quantiles(..., n=100, method="inclusive")`. El redondeo a dos decimales se aplicó al presentar los resultados.

`inference_ms` mide la ejecución de la cadena del adaptador después de decodificar la entrada: en Py-Feat, la llamada de detección y procesamiento de `Detectorv2`; en EmotiEffLib, la detección con YuNet, el recorte y la clasificación. No representa solo el clasificador emocional y no incluye decodificación, inicialización, comunicación entre procesos, persistencia ni el recorrido completo hasta el navegador. Las cadenas realizan operaciones diferentes y el coordinador ejecuta ambos workers en paralelo.

Los nombres de modelo persistidos son constantes dentro de la sesión:

| Herramienta | Modelo, versión, motor y dispositivo registrados |
| --- | --- |
| Py-Feat | `2.1.5 / Detectorv2 v28 + RetinaFace R34 / PyTorch CPU` |
| EmotiEffLib | `1.1.1 / mbf_va_mtl ONNX CPU + YuNet 2023mar` |

Como referencia de procedencia, el README actual fija las revisiones `d710b6f48edfed379ba422953ee2f123e250e698` para `face_multitask_v28`, `15191e03665fbf49e7610a1aee8d643f8a9119ca` para RetinaFace R34, `af25e14bafb151bcc285f8c55dd32ee44498dba0` para `mbf_va_mtl` y `f12e12798e8314f7c074a6656816c048dcc95b7a` para YuNet. Los adaptadores actuales verifican hashes de los pesos locales. Estas son las revisiones esperadas según el código y la documentación; sus hashes y revisiones no se persistieron como metadatos propios de la sesión 5 y no se verificaron históricamente en esta auditoría.

No hay filas de `workerpreparation` asociadas a esta sesión. No es posible documentar sus tiempos de inicio o calentamiento ni asegurar cómo se prepararon los workers. Su ausencia tampoco demuestra que los modelos estuvieran sin preparar: podrían haber estado cargados previamente.

## 4. Conteo de rostros detectados

La clasificación se calculó con `prediction.face_count`, incluyendo todas las predicciones de cada herramienta.

| Herramienta | Cero rostros | Un rostro | Varios rostros (>1) | Conteo ausente o inválido |
| --- | ---: | ---: | ---: | ---: |
| Py-Feat | 0 | 147 | 0 | 0 |
| EmotiEffLib | 0 | 147 | 0 | 0 |

Ambas herramientas registraron `status = 'ok'` en sus 147 predicciones. Los estados `no_face`, `multiple_faces`, `pending` y `error` tuvieron frecuencia cero. No hubo inconsistencias entre estado y conteo de rostros. Esta prueba no evalúa el comportamiento ante ausencia de rostro o presencia de varios rostros.

## 5. Coincidencia de etiquetas originales

Se emparejaron las etiquetas almacenadas en `prediction.predicted_emotion` mediante el mismo `frame_id`. Un par se consideró comparable si tenía una predicción por herramienta, ambas en `ok`, con un rostro y una etiqueta no vacía. Los 147 pares definitivos cumplieron esos requisitos; no hubo exclusiones.

La comparación fue **igualdad literal de las cadenas originales**, con distinción de mayúsculas y minúsculas. No se tradujeron etiquetas, no se eliminaron espacios, no se agruparon emociones, no se hizo correspondencia a seis clases y no se sustituyeron sinónimos. En Python se utilizó `etiqueta_pyfeat == etiqueta_emotiefflib`; el resultado se comprobó de forma independiente en SQLite con `COLLATE BINARY`.

| Resultado | Pares | Porcentaje de 147 |
| --- | ---: | ---: |
| Etiquetas originales idénticas | 85 | 57,82 % |
| Etiquetas originales diferentes | 62 | 42,18 % |

Desglose de las coincidencias literales:

| Etiqueta idéntica en ambas herramientas | Pares |
| --- | ---: |
| `Neutral` | 78 |
| `Anger` | 3 |
| `Surprise` | 2 |
| `Disgust` | 1 |
| `Fear` | 1 |
| **Total** | **85** |

La nomenclatura afecta este criterio: hubo 3 pares `Happy` / `Happiness` y 33 pares `Sad` / `Sadness`. Esos 36 pares se cuentan entre las diferencias porque las cadenas originales son distintas. No se incorporaron como coincidencias mediante una correspondencia semántica.

Se comprobó que las 294 predicciones conservan etiqueta, vector original no vacío con valores finitos y transformaciones registradas. Py-Feat conserva siete clases (`Neutral`, `Happy`, `Sad`, `Surprise`, `Fear`, `Disgust`, `Anger`); EmotiEffLib conserva ocho (`Anger`, `Contempt`, `Disgust`, `Fear`, `Happiness`, `Neutral`, `Sadness`, `Surprise`). No se descartó `Contempt` ni se modificaron estos vectores. No se compararon magnitudes de puntuación entre herramientas; el adaptador de EmotiEffLib solicita logits.

**El 57,82 % es una frecuencia de coincidencia literal entre herramientas, no exactitud.** No hay etiquetas de referencia ni autoinformes que permitan establecer cuál salida corresponde a la emoción experimentada. Tampoco se calculó una estimación poblacional o un intervalo de confianza: los fotogramas sucesivos de una misma prueba no son observaciones independientes.

## 6. Persistencia de los contadores de la sesión

Los valores de la columna «Panel informado» provienen de la descripción del usuario, no de una captura inspeccionada durante esta revisión.

| Contador | Panel informado | Registro persistido | Evaluación |
| --- | ---: | --- | --- |
| Seleccionados | 147 | `selected_samples = 147` | Persistido y coincidente |
| Enviados | 147 | `sent_samples = 147` | Persistido y coincidente |
| Recibidos | 147 | `received_samples = 147` | Persistido y coincidente |
| Pares completos | 147 | `complete_pairs = 147` | Persistido; coincide con los 147 pares reconstruidos |
| Omisiones | 0 | `skipped_samples = 0`; 0 fotogramas `dropped_busy` | Coincidente con el panel |
| Envíos sin confirmar | No reiterado en la actualización del usuario | `unconfirmed_samples = 0` | Cero almacenado en la sesión finalizada |
| Pares con error | 0 | No existe contador específico en `study_session`; 0 fotogramas `error` y 0 predicciones `error` | Cero errores reconstruidos desde los registros |

Los cuatro contadores principales son no nulos, iguales entre sí y coherentes con el número real de fotogramas y pares. El esquema no incluye un contador específico de errores en `study_session`; el valor cero se verificó mediante los estados de fotogramas y predicciones.

**La persistencia de los contadores finales queda verificada.** A diferencia de la revisión provisional, los valores están acompañados de una fecha y hora de cierre persistida. La revisión verifica los valores finales guardados y su consistencia con los registros recibidos; no dispone de un historial independiente de todos los eventos del navegador para auditar posibles eventos que nunca se hubieran registrado.

## 7. Fecha de cierre, estado final y registros incompletos

### 7.1. Fecha y hora de finalización

`study_session.ended_at = '2026-11-22 19:39:45.849351'` UTC, equivalente a las `13:39:45.849351` del 22 de noviembre de 2026 en America/Mexico_City (`-06:00`). Es posterior al inicio de la sesión y al último procesamiento, que terminó 1,587 s antes del cierre.

### 7.2. Registros pendientes, duplicados y errores

| Comprobación | Resultado |
| --- | --- |
| Identificadores de fotograma duplicados | 0 |
| Combinaciones `(frame_id, tool)` duplicadas | 0 |
| Fotogramas con estado `processing` | 0 |
| Fotogramas con estado `error` | 0 |
| Fotogramas con estado `dropped_busy` | 0 |
| Fotogramas sin el par esperado de herramientas | 0 |
| Predicciones con estado `pending` o `error` | 0 |
| Predicciones sin `processed_at`, etiqueta, vector válido o transformaciones | 0 |
| Predicciones con tiempo de inferencia ausente o inválido | 0 |
| Predicciones con detalle de error registrado | 0 |
| Capturas anteriores al inicio de sesión | 0 |
| Capturas posteriores al cierre | 0 |
| Procesamientos anteriores a su captura | 0 |
| Procesamientos posteriores al cierre | 0 |

### 7.3. Estado de sesión finalizada

La secuencia de inferencia y el registro administrativo de cierre están completos. `study_session` no tiene una columna `status`: en el modelo actual, una sesión se considera finalizada cuando `ended_at` deja de ser nulo. Esa condición se cumple, los contadores finales están presentes y no quedan fotogramas o predicciones pendientes.

En el código actual, **Detener captura** libera la cámara y detiene el muestreo; **Finalizar sesión** espera el último envío y solicita `POST /api/sessions/{id}/finish`, que persiste el cierre y los contadores. Los datos definitivos son coherentes con esa finalización. Las rutas de preparación y recepción de nuevos fotogramas comprueban `ended_at` y rechazan una sesión cerrada; se revisó esta condición en el código sin enviar solicitudes de escritura a la sesión real. SQLite no certifica retrospectivamente la liberación de las pistas de la cámara física.

La fecha y hora de fin y los contadores se leyeron tal como estaban almacenados después de la acción del usuario. No se completó ningún valor ni se alteró la sesión durante la auditoría.

## 8. Limitaciones y comprobaciones de la revisión

- Es una única prueba técnica local con 147 muestras, intervalo declarado de dos segundos y una separación prolongada entre el tramo inicial y los tres registros adicionales. El tramo inicial dura aproximadamente cinco minutos; el tiempo administrativo total es de casi 23 minutos. No permite generalizar a otras personas, equipos, cámaras, iluminación o cargas sostenidas mayores, ni validar captura continua durante toda la duración administrativa.
- Los 147 resultados por herramienta contienen un rostro. No evalúa tasas de fallo en escenas sin rostro, con varios rostros u otras entradas inválidas. Que no haya errores registrados tampoco certifica todas las posibles pérdidas anteriores al servidor.
- La sesión tiene cero presentaciones de estímulos y cero autoinformes asociados; los 147 `presentation_id` están vacíos. Es una prueba técnica y no una sesión experimental validada para estudiar exactitud frente al autoinforme.
- Las herramientas comparten el fotograma de referencia, pero sus detectores y transformaciones son diferentes. El registro de Py-Feat describe RGB/tensor CHW, RetinaFace y recorte de 256 × 256 con procesamiento interno a 224 × 224. El de EmotiEffLib describe YuNet sobre BGR para detección, recorte RGB cuadrado de 1,2× sin alineación y normalización de entrada a 112 × 112. No se presupone que ambos clasificadores reciban el mismo recorte o tensor.
- Los tiempos proceden de las mediciones almacenadas por los adaptadores y no se volvieron a medir con imágenes reales. No constituyen latencia total del sistema; no hay registros de preparación vinculados ni mediciones de CPU/RAM propias de esta sesión para explicar la variación.
- La auditoría del SHA-256 es relacional y de formato, acompañada de revisión del mecanismo actual de validación. Faltan bytes originales, acuses independientes persistidos y una versión de ejecución asociada a la sesión para una comprobación histórica completa.
- La base se encontró dentro de `data/`, ruta ignorada por Git. Las instrucciones del proyecto requieren ubicar los datos reales fuera del árbol del proyecto. No se movió la base ni se cambió su configuración en esta revisión.
- Se guardó únicamente este informe agregado, solicitado expresamente. No se copiaron datos individuales de la sesión ni evidencias visuales reales a `docs/`.

Comprobaciones de regresión indicadas en el README y realizadas durante la revisión anterior, antes de la finalización de la sesión:

| Comprobación | Resultado |
| --- | --- |
| `.venv-backend/Scripts/python.exe -m pytest -q` | 11 pruebas aprobadas |
| Suite `tests/frontend.test.mjs` | 6 pruebas aprobadas |
| `npm.cmd --prefix frontend run build` | TypeScript y compilación Vite correctos |

En aquella revisión, la suite de navegador se ejecutó desde una copia temporal de su archivo, conservando las aserciones y reubicando únicamente las rutas al manifiesto, la imagen sintética y las capturas de prueba. Usó una base SQLite temporal independiente, cámara sintética y servidores ligados a loopback en los puertos 8015 y 5175. Las capturas sintéticas se dirigieron a temporales para no sobrescribir la documentación existente. Los servidores temporales se detuvieron al terminar. Esos resultados se conservan como antecedentes y no se presentan como pruebas repetidas después del cierre.

En la revisión definitiva se contrastaron de nuevo, mediante consultas de solo lectura, la fecha de cierre, los seis contadores de sesión, el pareo, los estados, los duplicados, los campos de resultados y la integridad de SQLite. Se recalcularon las estadísticas con 147 observaciones por herramienta; la coincidencia literal se contrastó en Python y SQL y dio 85 de 147. La actualización es documental y no introduce cambios de código; no se repitieron las regresiones ni se activó la cámara. El hash del archivo SQLite permaneció igual durante la consulta.

### Consultas de referencia para reproducir la comprobación

Ejecutar sobre una conexión de solo lectura. Las consultas siguientes devuelven agregados o metadatos administrativos, sin imágenes ni identificadores de participantes.

```sql
-- Contadores y cierre.
SELECT id, ended_at, selected_samples, sent_samples, received_samples,
       complete_pairs, skipped_samples, unconfirmed_samples
FROM study_session WHERE id = 5;

-- Pareo: una fila de salida (2, 1, 1, 147).
WITH pares AS (
  SELECT f.id, COUNT(p.id) AS predicciones,
         SUM(CASE WHEN p.tool = 'Py-Feat' THEN 1 ELSE 0 END) AS pyfeat,
         SUM(CASE WHEN p.tool = 'EmotiEffLib' THEN 1 ELSE 0 END) AS emotiefflib
  FROM frame AS f LEFT JOIN prediction AS p ON p.frame_id = f.id
  WHERE f.session_id = 5 GROUP BY f.id
)
SELECT predicciones, pyfeat, emotiefflib, COUNT(*) AS fotogramas
FROM pares GROUP BY predicciones, pyfeat, emotiefflib;

-- Distribución de conteos y estados, incluyendo posibles valores NULL.
SELECT p.tool, p.face_count, p.status, COUNT(*) AS predicciones
FROM prediction AS p JOIN frame AS f ON f.id = p.frame_id
WHERE f.session_id = 5 GROUP BY p.tool, p.face_count, p.status;

-- Comparación literal, sin traducción o correspondencia de clases.
SELECT COUNT(*) AS pares_comparables,
       SUM(CASE WHEN a.predicted_emotion = b.predicted_emotion COLLATE BINARY
                THEN 1 ELSE 0 END) AS coincidencias_literales
FROM frame AS f
JOIN prediction AS a ON a.frame_id = f.id AND a.tool = 'Py-Feat'
JOIN prediction AS b ON b.frame_id = f.id AND b.tool = 'EmotiEffLib'
WHERE f.session_id = 5
  AND a.status = 'ok' AND b.status = 'ok'
  AND a.face_count = 1 AND b.face_count = 1
  AND a.predicted_emotion IS NOT NULL AND a.predicted_emotion <> ''
  AND b.predicted_emotion IS NOT NULL AND b.predicted_emotion <> '';
```

Para reproducir las estadísticas, seleccionar `p.tool, p.inference_ms` con la misma unión y el filtro `f.session_id = 5`, conservar todos los valores válidos por herramienta y aplicar la mediana y el P95 inclusivo definidos en la sección 3. La revisión definitiva encontró 147 valores válidos por herramienta, sin exclusiones.
