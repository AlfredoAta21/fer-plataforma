# Captura y almacenamiento diferido de fotogramas

Estudio FER · Validación técnica del 4 de diciembre de 2026. La interfaz independiente admite cámara web para pruebas técnicas personales autorizadas y video sintético para pruebas automatizadas. El tesista informó una prueba física de un minuto con 60 fotogramas; la confirmación manual y el contraste con la base local se documentan por separado más abajo.

## Diagnóstico inicial

El panel técnico original captura por defecto un PNG cada dos segundos y limita la resolución a 640 × 480. El navegador genera el UUID, la hora UTC y el SHA-256. FastAPI valida esos datos, reserva el fotograma en SQLite y ejecuta ambos workers sobre los mismos bytes en memoria. El resultado tiene estados de inferencia, conteos, puntuaciones y cajas. El PNG de la vista técnica se conserva en memoria durante su visualización.

El módulo diferido reutiliza `SharedFrame` para comprobar el hash y los modelos `Participant`, `StudySession` y `Presentation` para enlazar los metadatos. La aplicación independiente `backend.app.deferred:app` sirve su propia página y API. El panel del investigador, sus controles, los workers, la API de inferencia inmediata y las cuatro pantallas del participante se verifican con las pruebas existentes. Los entregables técnicos de las actividades 2.6 a 2.9 se mantienen locales y se excluyen expresamente de este incremento.

## Captura, directorios y SQLite

La fuente predeterminada es **Cámara web**. La página solicita el permiso del navegador al pulsar **Activar cámara** después de marcar la autorización de uso y almacenamiento facial local. La vista previa usa `getUserMedia` con `audio: false` y mantiene su frecuencia. **Iniciar prueba** empieza el almacenamiento por separado. La opción **Video sintético** genera una vista previa de 30 FPS para reproducir las pruebas.

En ambas fuentes, el capturador selecciona un fotograma por segundo, conserva la proporción, limita el PNG a 640 × 480 y envía sus bytes originales con su UUID, dimensiones, hora UTC, posición en la secuencia, intervalo observado y SHA-256. La cola admite una codificación o un envío activo. Una oportunidad tardía, ocupada o sin imagen disponible se registra como omisión. Los reintentos conservan la misma identidad, bytes y cabeceras. Al terminar se liberan las pistas antes de esperar la confirmación del envío en curso. La desconexión y la salida de la vista web también detienen la captura. La pantalla muestra los contadores y el espacio guardado por sesión.

`FER_DEFERRED_ROOT` y `FER_DEFERRED_DB_PATH` requieren rutas absolutas en disco local y fuera del repositorio. El diagnóstico acepta una base de prueba nueva o una preparada por el propio diagnóstico. La base principal queda separada. Los archivos se organizan mediante identificadores internos y el UUID, con el siguiente formato.

```text
<FER_DEFERRED_ROOT>/
  participante-<id>/
    sesion-<id>/
      sin-presentacion/<frame_id>.png
      presentacion-<id>/<frame_id>.png
```

Las sesiones de diagnóstico funcionan sin estímulo ni presentación. Cuando se suministra una presentación existente, FastAPI comprueba que corresponda a la sesión y calcula el tiempo relativo a partir de su inicio en UTC.

| Tabla aditiva | Datos |
| --- | --- |
| `deferred_capture` | Identificador, fuente `webcam` o `synthetic`, estado `open`, `finished` o `interrupted` y contadores finales del navegador cuando el cierre se confirma. Incluye la secuencia y causa de cada omisión o fallo informado y, cuando corresponde, la causa de interrupción de la cámara. |
| `deferred_frame` | UUID único, sesión y presentación opcional. Secuencia única por sesión, fecha UTC, tiempo relativo, intervalo nominal y observado, SHA-256, dimensiones, tamaño, ruta relativa y tiempo de almacenamiento. |

El estado `stored` se confirma solo cuando existen el PNG y la fila persistida. El estado de procesamiento `pending` queda separado. La base diagnóstica añade `deferred_capture.source` al abrir una versión anterior. SQLite asigna `synthetic` a los registros históricos, que proceden de la versión que solo admitía esa fuente. Los fotogramas heredan la fuente de su sesión y los recibos la muestran. La migración conserva las filas y archivos anteriores. El arranque del backend habitual conserva su esquema. Las predicciones y preparaciones de modelos permanecen vacías durante la captura diferida.

| Ruta de diagnóstico | Operación |
| --- | --- |
| `POST /api/deferred/sessions` | Crea una sesión técnica con confirmación de almacenamiento y fuente. Las solicitudes anteriores sin fuente conservan el valor `synthetic`. |
| `PUT /api/deferred/sessions/{id}/frames/{frame_id}` | Valida y guarda el PNG original. Un reintento idéntico devuelve el mismo registro. Un UUID o número de secuencia usado con otros datos devuelve `409`. |
| `GET /api/deferred/sessions/{id}/frames/{frame_id}` | Devuelve el recibo después de verificar que el archivo sigue disponible, que corresponde al UUID y que pasan tamaño y SHA-256. |
| `GET /api/deferred/sessions/{id}` | Devuelve el estado de sesión y los totales persistidos. Incluye los huecos observables hasta la última secuencia. |
| `POST /api/deferred/sessions/{id}/finish` | Cierra con los contadores del navegador y los concilia con SQLite. |
| `GET /api/deferred/audit` | Comprueba tamaño, hash y ruta de cada archivo. Enumera problemas y sesiones abiertas o interrumpidas. |

## Integridad y recuperación

1. FastAPI verifica el SHA-256, el tipo de PNG, las dimensiones, el fin del archivo y la decodificación. La comprobación se hace sobre los mismos bytes que se escribirán. El navegador y el backend limitan el tamaño de la captura.
2. SQLite adquiere el bloqueo de escritura y prepara la fila. El servidor escribe un temporal en la carpeta de destino, sincroniza sus datos y verifica el hash del temporal. Un enlace físico publica el archivo de forma atómica con el nombre UUID. Si ese nombre existe, se protege el original. El disco de prueba debe admitir enlaces físicos, como NTFS.
3. Se confirma SQLite y se devuelve el recibo. Si se pierde la respuesta, el navegador consulta el recibo o reintenta con los mismos bytes. Si se interrumpe antes de publicar, puede quedar un temporal. Si se interrumpe después de publicar y antes de confirmar SQLite, el PNG aparece como huérfano. Un reintento con el mismo destino y bytes verificados puede registrar ese archivo. La auditoría identifica los temporales y huérfanos sin borrarlos.
4. Un registro sin archivo da un error de integridad. Un reenvío idéntico puede reponerlo. Si el archivo está dañado o difiere, se conserva para revisión. Un fallo de escritura revierte la fila. La falta de espacio se informa con HTTP `507`. Las rutas resueltas se limitan al directorio aprobado y los enlaces de directorio se excluyen de la inspección.
5. Tras reiniciar el servidor de diagnóstico, las sesiones aún abiertas se marcan `interrupted`. Se conservan los PNG confirmados y el último número de secuencia. Si se pierde el navegador antes del cierre, SQLite desconoce las oportunidades que nunca recibió después del último fotograma confirmado. Esos contadores quedan ausentes en vez de inferirse. La auditoría lista las sesiones abiertas antes del reinicio como candidatas a revisión.

La recuperación se probó ante fallos inyectados de escritura y confirmación. La sincronización y auditoría permiten detectar daño o ausencia después de un corte. La durabilidad frente a pérdida de energía depende del sistema de archivos y del dispositivo.

## Prueba manual independiente

Si está abierta la versión anterior del diagnóstico, detenla con **Ctrl+C** en su terminal. Luego, desde la raíz del proyecto, inicia el diagnóstico en PowerShell.

```powershell
.\.venv-backend\Scripts\python.exe -m backend.app.deferred
```

El comando guarda las pruebas en `Estudio-FER-Diferido`, una carpeta hermana del proyecto y fuera de su árbol. Los PNG se encuentran en `imagenes` y SQLite en `captura.sqlite3`. Para abrir la carpeta de imágenes desde otra terminal situada en la raíz del proyecto, usa este comando.

```powershell
explorer.exe '..\Estudio-FER-Diferido\imagenes'
```

1. Abre el diagnóstico y conserva **Cámara web** como fuente. Marca la autorización de uso de la cámara y almacenamiento local de imágenes faciales para tu prueba personal. [Diagnóstico local](http://127.0.0.1:8030/)
2. Pulsa **Activar cámara** y acepta el permiso del navegador. Comprueba que la vista previa es fluida y que se siguen mostrando cero PNG guardados. Para salir de la vista previa, usa **Apagar cámara**.
3. Elige **1 minuto** y pulsa **Iniciar prueba**. Mantén la pestaña visible durante la prueba. Comprueba los contadores de capturados, enviados y almacenados, las omisiones, los errores y el espacio utilizado. Cierra antes con **Terminar captura** si lo necesitas.
4. Al terminar, comprueba que la cámara quedó apagada y anota el identificador de la sesión. Repite el recorrido para **5 minutos** y **10 minutos**. Con captura a tiempo y sin omisiones, los máximos esperados son 60, 300 y 600 PNG.
5. Desde otra terminal, consulta el estado de una de las sesiones. Debe indicar `source = webcam`, `status = finished` y el total guardado. La auditoría valida los archivos registrados en el almacén, incluidos los de pruebas anteriores.

```powershell
Invoke-RestMethod 'http://127.0.0.1:8030/api/deferred/audit' | ConvertTo-Json -Depth 5
$idSesion = Read-Host 'Identificador de la sesión mostrado al terminar'
Invoke-RestMethod "http://127.0.0.1:8030/api/deferred/sessions/$idSesion" | ConvertTo-Json -Depth 5
```

### Pruebas con SQLite temporal

Para una medición reproducible o para las pruebas automatizadas, inicia otra instancia del diagnóstico con su configuración temporal en el puerto `8035`. La instancia personal del puerto `8030` y su almacén quedan separados. Usa el mismo par de rutas temporales si vas a reiniciar para inspeccionar una sesión interrumpida.

```powershell
$pruebaFER = Join-Path $env:TEMP ('fer-diferido-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $pruebaFER | Out-Null
$env:FER_DEFERRED_ROOT = Join-Path $pruebaFER 'imagenes'
$env:FER_DEFERRED_DB_PATH = Join-Path $pruebaFER 'prueba.sqlite3'
.\.venv-backend\Scripts\python.exe -m uvicorn backend.app.deferred:app --host 127.0.0.1 --port 8035
```

Para reproducir la medición, inicia el diagnóstico con una base y carpeta de imágenes nuevas. El script selecciona **Video sintético** y abre tres sesiones simultáneas de uno, cinco y diez minutos. Para medir una duración sola, pasa `--minutes 1`, `--minutes 5` o `--minutes 10`. Usa otra base temporal para las pruebas de navegador, que simulan el permiso y la pista de cámara.

```powershell
$env:FER_DEFERRED_TEST_URL = 'http://127.0.0.1:8035'
node --test tests/deferred_browser.test.mjs
```

El ensayo de rendimiento exige otra base y carpeta de imágenes nuevas: reinicia la instancia de prueba con nuevas rutas temporales antes de ejecutarlo. No uses el almacén personal ni reutilices la base de la suite de navegador.

```powershell
node tests/deferred_benchmark.mjs --url http://127.0.0.1:8035 --output data/captura-diferida-rendimiento.json
```

## Pruebas automatizadas

| Verificación | Resultado |
| --- | --- |
| `python -m pytest -q` | 31 pruebas aprobadas. Incluyen el registro de ambas fuentes, la migración, la conservación de bytes y SHA-256, la ausencia de invocaciones al coordinador y las pruebas existentes de integridad y recuperación. |
| `node --test tests/deferred_browser.test.mjs` | 7 pruebas aprobadas en Edge con una pista simulada. Se verificaron permiso explícito sin audio, rechazo y cancelación, cambio de fuente, desconexión, liberación de pistas, captura a 1 FPS y cierre. La prueba capturó PNG de 640 × 360 desde una fuente de 1280 × 720 y comparó su SHA-256 con los bytes enviados. Se conservaron las pruebas de reintento y falta de espacio. |
| `npm.cmd --prefix frontend test` | 10 pruebas aprobadas sobre SQLite temporal. Incluyen las pantallas del participante, identificación y recuperación de sesión, permiso de cámara sintética y captura inmediata con ambos workers y cajas. |
| `npm.cmd --prefix frontend run build` | Compilación de producción correcta. El árbol de `frontend/`, la API de captura inmediata, el coordinador y los workers conservaron el contenido del commit de origen. |
| `node tests/deferred_benchmark.mjs --minutes 1` | Revalidación sintética para la publicación. Se guardaron y verificaron 60 de 60 PNG, con cero omisiones y errores. El intervalo observado medio fue 1 000,02 ms. |

La inspección de las bases temporales del diagnóstico diferido confirmó `integrity_check = ok`, cero referencias inválidas y cero filas de captura inmediata, predicciones o preparación de modelos. Se verificaron tamaño y SHA-256 de los 6 PNG de la suite de navegador y de los 60 del ensayo de un minuto. Todos los PNG del diagnóstico quedaron en `pending`. El panel original se probó con otra base temporal independiente. La revalidación no repitió los ensayos históricos de cinco y diez minutos ni activó la cámara física; sus resultados se conservan como antecedentes separados.

## Rendimiento sintético histórico a 1 FPS

Tres sesiones de 1, 5 y 10 minutos comenzaron en paralelo en la misma laptop. Los ensayos se ejecutaron con Microsoft Edge sin interfaz visible, video sintético a 30 FPS, PNG de 640 × 480 y almacenamiento NTFS local. Durante parte de la medición también corrieron verificaciones de regresión. El equipo usa Windows 11, AMD Ryzen 7 5700U con 16 procesadores lógicos y 13,9 GiB de RAM disponibles para el sistema.

| Duración | Oportunidades | Seleccionados | Enviados | Guardados | Omisiones | Errores | Intervalo real medio / P95 | Escritura media / P95 | Tamaño medio | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: |
| 1 min | 60 | 60 | 60 | 60 | 0 | 0 | 1 000,06 / 1 012,30 ms | 8,75 / 16,07 ms | 590 329 B | 33,78 MiB |
| 5 min | 300 | 300 | 300 | 300 | 0 | 0 | 999,97 / 1 013,40 ms | 6,66 / 9,84 ms | 590 326 B | 168,89 MiB |
| 10 min | 600 | 600 | 600 | 600 | 0 | 0 | 1 000,00 / 1 011,90 ms | 6,73 / 12,04 ms | 590 332 B | 337,79 MiB |

Los envíos se cuentan una vez por UUID. La escritura mide publicación, sincronización y verificación del archivo. La ida y vuelta desde el navegador, que también incluye validación y confirmación en SQLite, tuvo un P95 de 49,40 ms en el ensayo de diez minutos. Ese ensayo guardó 60 archivos en cada uno de sus diez bloques de 60 oportunidades.

La auditoría final comprobó la ruta, el UUID, el tamaño y el SHA-256 de los 960 archivos. El total fue de 566 716 358 bytes. SQLite devolvió `integrity_check = ok` y cero referencias inválidas. Los tres cierres quedaron confirmados y los 960 fotogramas quedaron pendientes de procesamiento. Las tablas de captura inmediata, predicciones, preparaciones y presentaciones quedaron vacías en la base del ensayo. [Resultados sintéticos y auditoría](captura-almacenamiento-diferido-resultados.json).

## Confirmación manual y contraste local

El tesista confirmó personalmente una prueba de un minuto con la cámara física de su laptop, a 1 FPS, en la que indicó haber capturado los 60 fotogramas esperados. Se conserva como **confirmación manual comunicada por el usuario**, separada de las pruebas automatizadas y de las mediciones sintéticas históricas. No se atribuyen a esta declaración tiempos de escritura, tamaños, hashes ni otras mediciones que no fueron proporcionadas.

La revisión de metadatos del almacén externo indicado se realizó mediante SQLite en modo `ro`, con `PRAGMA query_only=ON` y una transacción de lectura. Se encontró una única sesión con fuente `webcam`, finalizada, con 60 oportunidades, 59 seleccionados, 59 enviados, 59 confirmados y 59 filas de fotogramas. Registra una omisión por `busy` y cero errores de captura. La integridad de SQLite devolvió `ok`, sin infracciones de claves foráneas, y los bytes del archivo SQLite permanecieron iguales antes y después de esa consulta.

**La base consultada no corrobora el total de 60 PNG guardados.** Ante la diferencia y sin una identificación confirmada de la prueba comunicada, no se atribuye inequívocamente ese registro a la confirmación manual. No se inspeccionó el contenido de las imágenes físicas ni se modificaron archivos o registros. Queda pendiente aclarar si se trata de esa sesión o de otra prueba; no se presenta una auditoría de integridad de 60 imágenes físicas como realizada.

## Privacidad y pendientes

El uso de la webcam se limita a las pruebas técnicas personales autorizadas por el tesista. El navegador mantiene el PNG en memoria durante el envío y el reintento, y lo envía al servidor local. El servidor entrega recibos y auditorías, y conserva los PNG en el directorio indicado al iniciar. Las pruebas automatizadas usan entradas sintéticas. El informe distingue sus resultados de la confirmación manual y del contraste agregado de metadatos locales; no incorpora imágenes físicas, identificadores de participantes ni rutas privadas. La política definitiva de conservación y eliminación queda pendiente de acuerdo con el director.

| Decisión pendiente para imágenes reales | Contenido por aprobar |
| --- | --- |
| Consentimiento informado | Explicar de forma expresa el almacenamiento local de imágenes faciales, su finalidad, las personas con acceso y qué ocurre al retirar el consentimiento. |
| Protección y acceso | Definir ubicación y permisos de Windows, responsables de acceso, cifrado y tratamiento de copias de respaldo. |
| Conservación y eliminación | Aprobar plazos, la forma de verificar el borrado y el tratamiento de copias y archivos huérfanos. La auditoría solo identifica incidencias. |
| Sesiones interrumpidas | Definir quién decide si una sesión parcial se recupera, se invalida o se elimina y cómo quedará constancia. |

Quedan por aprobar la recolección con participantes y su consentimiento. La medición histórica caracteriza la fuente sintética y la laptop. La integración de webcam se verificó automáticamente con una pista simulada. La prueba física de un minuto fue comunicada por el tesista con la discrepancia documental descrita arriba; las pruebas físicas de cinco y diez minutos y la identificación inequívoca del registro de un minuto siguen pendientes.

## Archivos del incremento

| Área | Archivos |
| --- | --- |
| Aplicación y API | `backend/app/deferred.py`, `backend/app/api/deferred.py`, `backend/app/schemas/deferred.py` |
| SQLite y archivos | `backend/app/database/sqlite.py`, `backend/app/models/deferred.py`, `backend/app/services/deferred_storage.py` |
| Página técnica independiente | `backend/app/diagnostics/deferred.html`, `backend/app/diagnostics/deferred.js` |
| Pruebas y medición | `tests/test_deferred_capture.py`, `tests/deferred_browser.test.mjs`, `tests/deferred_benchmark.mjs` |
| Documentación y evidencia | `README.md`, `docs/captura-almacenamiento-diferido.md`, `docs/captura-almacenamiento-diferido-resultados.json` |

El ajuste de cámara modificó `backend/app/deferred.py`, `backend/app/api/deferred.py`, `backend/app/schemas/deferred.py`, `backend/app/models/deferred.py`, `backend/app/diagnostics/deferred.html`, `backend/app/diagnostics/deferred.js`, `tests/test_deferred_capture.py`, `tests/deferred_browser.test.mjs`, `tests/deferred_benchmark.mjs`, `README.md` y este informe. Los resultados históricos conservan su archivo JSON.
