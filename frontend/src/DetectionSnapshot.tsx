import { useState } from 'react'
import type { FrameResult } from './captureApi'

export function DetectionSnapshot({ frame, url }: { frame: FrameResult; url: string }) {
  const [show, setShow] = useState(true)
  return (
    <section className="card detection-snapshot" aria-labelledby="snapshot-title">
      <h2 id="snapshot-title">Último fotograma procesado</h2>
      <p className="registration-help">Las cajas corresponden a este fotograma, identificado por {frame.frame_id}.</p>
      <label className="overlay-toggle"><input type="checkbox" checked={show} onChange={(event) => setShow(event.target.checked)} /> Mostrar cajas delimitadoras</label>
      <div className="snapshot-image">
        <img src={url} alt="Fotograma local procesado en memoria" />
        {show && <svg viewBox={`0 0 ${frame.width} ${frame.height}`} role="img" aria-label="Cajas detectadas por ambas herramientas">
          {frame.predictions.map((prediction, toolIndex) =>
            prediction.regions?.map((region, index) => (
              <rect key={`${prediction.tool}-${index}`} x={region.box[0]} y={region.box[1]}
                width={region.box[2]} height={region.box[3]} fill="none" stroke={toolIndex === 0 ? '#2449a7' : '#9a4615'}
                strokeWidth={2} strokeDasharray={toolIndex === 0 ? undefined : '8 4'} data-tool={prediction.tool} />
            )))}
        </svg>}
      </div>
      <p className="box-legend"><span>Py-Feat — línea continua</span><span>EmotiEffLib — línea discontinua</span></p>
    </section>
  )
}
