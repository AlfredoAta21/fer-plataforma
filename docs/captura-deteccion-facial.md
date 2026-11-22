# Captura y detección facial · TS-2.8 y TS-2.9

## Implementación

La rama de trabajo es `feature/captura-deteccion-facial`, creada desde el commit `e062362` con el árbol limpio. Se reutilizaron el flujo participante, los adaptadores FER, el coordinador y la API de captura. Se conservaron los recursos de Inter, el logotipo y las reglas visuales activas del prototipo de referencia.

La configuración inicial del panel técnico sigue en dos segundos y 640 × 480 como máximo. El investigador puede elegir intervalos de 0,5, 1, 1,5, 2 o 3 segundos y límites de 320 × 240, 480 × 360 o 640 × 480. La imagen conserva su relación de aspecto y su tamaño real se muestra en el panel y se guarda con cada fotograma. El intervalo también queda guardado. Los ajustes viven en memoria de esa prueba técnica y se restablecen al recargar la página.

La carga de los modelos ocurre antes del botón de captura. Cada worker hace dos pasadas de calentamiento con píxeles grises generados, a 640 × 480. Py-Feat ejecuta su pipeline completo y EmotiEffLib calienta YuNet y el clasificador de forma explícita, incluso cuando la imagen de calentamiento carece de rostro. Se registran por separado la inicialización, incluidas importaciones y verificación de pesos, y el calentamiento. Repetir la preparación de un proceso disponible reutiliza los pesos y los tiempos iniciales de ese proceso.

`GET /api/workers` expone los estados `uninitialized`, `loading`, `ready`, `processing` y `error`. La interfaz los presenta en español y permite detener la cámara mientras los workers trabajan. Los registros de preparación se guardan en `workerpreparation` asociados a la sesión. Una captura técnica envía `X-Require-Ready: true` y el backend exige que ambos procesos estén disponibles antes de aceptar la imagen. El acceso previo de diagnóstico a la API conserva su capacidad de inicialización al primer uso.

El navegador obtiene un único PNG, UUID, timestamp UTC y SHA-256. Los workers verifican la misma entrada antes de decodificar. La visualización de cajas usa el último PNG en memoria y un SVG superpuesto asociado a su `frame_id`. Los dibujos se producen fuera del canvas de captura y de los bytes enviados a los modelos. La imagen visualizada se libera al sustituirla, detener la cámara o abandonar el panel.

El panel muestra seleccionados, enviados, recibidos, pares completos, descartes, envíos sin confirmar y pares con error. Un par completo aquí contiene dos resultados terminales sin errores de ejecución, incluidos los estados `no_face` o `multiple_faces`. Los intervalos omitidos mientras hay una solicitud pendiente se contabilizan antes de seleccionar una imagen. Un descarte del coordinador se aplica a ambas herramientas. Los contadores del cliente se guardan al pulsar **Finalizar sesión**; un cierre abrupto puede impedir ese último registro.

Ante un error de ejecución devuelto por los workers, el panel detiene la cámara y permite volver a preparar las herramientas. El estado y el detalle quedan asociados al fotograma. El historial visible conserva hasta veinte errores de esta prueba; los registros persistidos permanecen en SQLite.

## Regiones y preprocesamiento

Las coordenadas se expresan en píxeles del PNG original de trabajo, como `[x, y, ancho, alto]`. Las cajas pueden salir del marco. Los registros históricos conservan `regions = null` cuando esa información no existía.

- **Py-Feat 2.1.5, Detectorv2 v28 y RetinaFace R34** conserva el umbral de detección de 0,5 y la identidad desactivada. Se observan las cajas y los recortes reales devueltos por `detect_faces`, que aplica el recorte cuadrado con expansión de 1,2 y relleno a 256 × 256. El modelo sigue aplicando su preprocesamiento a 224 × 224 y devuelve siete salidas softmax. La instrumentación conserva las llamadas y las entradas originales. [Código de Detectorv2 usado](https://github.com/cosanlab/py-feat/blob/v2.1.5/feat/detector_v2.py)
- **EmotiEffLib 1.1.1, mbf_va_mtl y YuNet 2023mar** conserva confianza 0,70, NMS 0,30 y topK 5000. YuNet recibe BGR del tamaño original. Si detecta un rostro, se recorta un cuadrado RGB centrado con expansión 1,2 y relleno negro fuera del marco. El clasificador aplica 112 × 112, escala por 255 y normalización con media y desviación 0,5 y devuelve ocho logits. Para cero o varios rostros el clasificador se omite y sus puntuaciones quedan nulas. Las cajas detectadas se conservan en todos esos casos. [API de YuNet](https://docs.opencv.org/4.x/df/d20/classcv_1_1FaceDetectorYN.html)

Los parámetros y los pesos son los verificados en el diagnóstico anterior. `detection_ms` de Py-Feat incluye la preparación de los recortes; `classification_ms` mide su `forward` multitarea completo. Los tiempos de EmotiEffLib delimitan YuNet y el clasificador con su preprocesamiento. El total de captura y solicitud del navegador incluye codificación PNG, hash, HTTP, inferencia y persistencia.

Las etiquetas y puntuaciones se conservan en su escala original. La calibración y la correspondencia entre las clases son análisis metodológicos posteriores.

## Resultados medidos el 21 de noviembre de 2026

La laptop Ryzen 7 5700U ejecutó los dos workers en CPU, con los pesos y los parámetros anteriores. La inicialización tardó 13 766,85 ms para Py-Feat y 1 050,24 ms para EmotiEffLib. Sus dos pasadas de calentamiento tardaron 1 733,11 y 59,84 ms, respectivamente. Los ensayos de captura comenzaron después de ese calentamiento. [Registro completo y muestras](captura-deteccion-facial-resultados.json)

| Intervalo | Oportunidades en 12 s | Enviados y pares completos | Omitidos | Mediana | p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0,5 s | 24 | 12 | 12 | 868,11 ms | 900,19 ms |
| 1 s | 12 | 12 | 0 | 885,27 ms | 958,83 ms |
| 1,5 s | 8 | 8 | 0 | 1 067,81 ms | 1 118,43 ms |
| 2 s | 6 | 6 | 0 | 907,65 ms | 1 062,89 ms |
| 3 s | 4 | 4 | 0 | 912,36 ms | 926,70 ms |

| Intervalo | Oportunidades en 60 s | Enviados y pares completos | Omitidos | Mediana | p95 | CPU mediana de los procesos | RAM máxima de los procesos |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0,5 s | 120 | 58 | 62 | 904,52 ms | 1 031,76 ms | 8,99 % | 1 012,99 MiB |
| 1 s | 60 | 45 | 15 | 950,48 ms | 1 165,56 ms | 7,78 % | 1 016,87 MiB |
| 1,5 s | 40 | 40 | 0 | 891,29 ms | 940,34 ms | 6,24 % | 1 019,59 MiB |
| 2 s | 30 | 30 | 0 | 895,26 ms | 966,67 ms | 4,23 % | 1 022,47 MiB |
| 3 s | 20 | 20 | 0 | 997,24 ms | 1 264,27 ms | 4,10 % | 1 024,32 MiB |

Los diez ensayos sumaron 324 oportunidades, 235 PNG enviados y recibidos, 235 pares completos y 89 omisiones antes de seleccionar imagen. Cada PNG recibido produjo las dos filas vinculadas a su UUID y SHA-256, verificadas desde SQLite. No hubo errores de ejecución en esos pares. Los omitidos se debieron a la política de una solicitud pendiente. Durante el ensayo de 1 s, el uso total de CPU del sistema llegó a 87,7 %, lo que incluye otros procesos de la laptop. La primera lectura de CPU global de cada hilo de medición se excluye del resumen porque psutil aún no tiene un intervalo de referencia.

En los ensayos sostenidos, las medianas de detección y clasificación de Py-Feat fueron 631,14 y 236,78 ms; las de EmotiEffLib fueron 18,15 y 7,38 ms. Estas etapas tienen los alcances distintos descritos arriba. La frecuencia de 0,5 s excedió la capacidad observada y 1 s presentó pérdidas sostenidas. A 1,5 s se completaron todas las oportunidades de ese minuto. Se conservó la configuración provisional de 2 s para revisión del investigador.

Las composiciones con cero, uno y dos rostros devolvieron los conteos esperados en ambas herramientas. Las posiciones laterales y el recorte parcial del borde también devolvieron un rostro. Para las inclinaciones de ±20 grados y las oclusiones sintéticas de boca y de un ojo, Py-Feat devolvió `no_face` y YuNet detectó un rostro. La compresión horizontal conservó una detección en ambas. Se guardaron las cajas y los resultados completos de estos once casos. Estos resultados describen las transformaciones de una sola ilustración.

## Procedimiento de prueba manual

  1. Instala los requisitos del README y ejecuta FastAPI con una base fuera del repositorio. Una opción de PowerShell es `$env:FER_DB_PATH = Join-Path $env:LOCALAPPDATA 'EstudioFER/piloto-local.sqlite3'` antes de iniciar Uvicorn. En otra terminal inicia Vite y abre `http://127.0.0.1:5173/investigador`.
2. Registra un código de prueba y el consentimiento provisional. Pulsa **Preparar herramientas** y espera a que las dos indiquen **Disponible**. Revisa los tiempos de inicialización y calentamiento. La cámara debe seguir apagada.
3. Conserva inicialmente dos segundos y 640 × 480. Pulsa **Iniciar captura** y concede permiso en el navegador. Realiza una toma de 30 segundos con un rostro visible. Comprueba la resolución real, el UUID, las cajas y las dos filas de resultados. **Detener captura** debe apagar el indicador físico y la vista previa.
4. Prueba por separado 30 segundos sin rostro, desplazamientos laterales, inclinación de cabeza y oclusión parcial. Observa los estados y las cajas del último fotograma procesado. Para varios rostros, usa primero las pruebas sintéticas incluidas. La prueba física con otras personas requiere su consentimiento.
5. Repite una toma breve rechazando el permiso del navegador, y otra desconectando el dispositivo o deshabilitando la cámara durante la verificación. Debe aparecer el error correspondiente y apagarse la captura. La denegación puede requerir restablecer el permiso del sitio desde el navegador antes de repetir.
6. Para una prueba prolongada, ejecuta diez minutos a dos segundos con ambos modelos ya calientes. Anota la hora, resolución, contadores y errores al principio y al final. Puedes observar CPU y memoria en el Administrador de tareas. Evita iniciar otras inferencias durante esa medición. Revisa el incremento de omitidos, la estabilidad de la latencia y si la cámara se apaga al ocultar la pestaña.
7. Al terminar, pulsa **Finalizar sesión**. Copia el número de sesión y el último UUID del panel. Consulta `http://127.0.0.1:8000/api/sessions/SESION/frames/FRAME_ID` para comprobar que las dos predicciones pertenecen al mismo objeto, con el mismo SHA-256. El resumen del cliente queda en la sesión y las pérdidas admitidas por el coordinador quedan como filas `dropped_busy`.

Las imágenes faciales se mantienen en memoria durante el trabajo activo. El ensayo físico lo realiza el usuario con autorización. La versión de consentimiento y el tratamiento de los metadatos continúan pendientes de revisión metodológica.

## Reproducir la medición automatizada

Desde la raíz, con los pesos locales instalados y el entorno del backend preparado, ejecuta lo siguiente.

```powershell
.\.venv-backend\Scripts\python.exe -m pip install --use-feature=truststore -r backend\requirements-dev.txt
.\.venv-backend\Scripts\python.exe -m tests.capture_benchmark --output data\captura-benchmark.json
```

El ensayo usa SQLite temporal, procesos reales y las cinco frecuencias solicitadas. Cada frecuencia se mide durante 12 segundos y después durante 60 segundos. Los instantes planificados usan un reloj monotónico y una sola solicitud pendiente. El tiempo medido incluye ASGI, ambos workers, validación y persistencia; la prueba de rendimiento excluye la cámara física, la codificación en navegador y el transporte HTTP real. La prueba de navegador cubre esos puntos con una fuente sintética.

El monitor toma muestras de CPU y RAM cada segundo con psutil 7.2.2. La CPU de los procesos se normaliza por los 16 procesadores lógicos, de forma que 100 % representa la capacidad de toda la máquina. La RAM es la suma de RSS del proceso de prueba y sus workers y puede contabilizar páginas compartidas varias veces. El consumo total de CPU del sistema se registra aparte. [Referencia de psutil](https://psutil.io/)

## Verificación de interfaces y capturas

Se ejecutaron las pruebas de Python, TypeScript/Vite y navegador con Edge. El recorrido de interfaz comprobó permiso rechazado, cancelación antes de recibir el permiso, liberación de la cámara al navegar y una desconexión del track de vídeo. Las pruebas técnicas seleccionaron 320 × 240 y un segundo y verificaron esos valores en el PNG recibido y sus cabeceras. Una nueva prueba volvió a partir de los valores provisionales 640 × 480 y dos segundos.

Pasaron once pruebas de Python, seis de navegador, la compilación y `pip check`. Se reprodujeron `tests.fer_probe` y `tests.stage2_probe`. Para el PNG de la primera etapa, la diferencia máxima respecto a las puntuaciones documentadas fue 0,0 en ambas herramientas. El diagnóstico de la segunda etapa completó sus doce pares a dos segundos, verificó cero, uno y varios rostros y admitió una pareja de una ráfaga de seis, registrando cinco descartes pareados.

Las cajas visibles se compararon con las coordenadas reales de ambas respuestas y el SHA-256 del PNG visualizado coincidió con el de la entrada enviada. Activar y desactivar los dibujos modifica únicamente la superposición visual. Se comprobaron las cajas con una fuente de vídeo sintética de un rostro, incluyendo la vista móvil.

Las capturas muestran la ilustración sintética y las respuestas reales de los modelos. [Panel en escritorio](captura-deteccion-facial/panel-escritorio.png) · [Panel en móvil](captura-deteccion-facial/panel-movil.png)

## Límites y próximas verificaciones

Las rotaciones y deformaciones de la ilustración permiten verificar entradas cambiantes. Una compresión horizontal es una aproximación geométrica para probar robustez, y la pose real requiere ensayos físicos autorizados. La latencia y el uso de CPU varían con la carga, temperatura y alimentación de la laptop. Las pruebas iniciales de 60 segundos por frecuencia complementan la toma prolongada manual de diez minutos.

El perfil de Py-Feat incluye detección y una red multitarea con más salidas que las seis emociones del estudio. Las optimizaciones a evaluar son el número de hilos de CPU y la menor resolución dentro del panel técnico. Toda evaluación debe comprobar primero que mantiene los resultados sobre el mismo PNG. Se conservó el cálculo completo del modelo y sus parámetros en esta etapa.
