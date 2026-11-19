const icons = {
  video: <><rect x="3" y="5" width="13" height="14" rx="2" /><path d="m16 10 5-3v10l-5-3" /></>,
  face: <><rect x="4" y="3" width="16" height="18" rx="6" /><path d="M8 10h1m6 0h1m-7 5h6" /></>,
  survey: <><rect x="5" y="3" width="14" height="18" rx="2" /><path d="M9 8h6m-6 4h6m-6 4h3" /></>,
}

export function FeatureIcon({ name }: { name: keyof typeof icons }) {
  return <span className="icon-box" aria-hidden="true"><svg viewBox="0 0 24 24">{icons[name]}</svg></span>
}

export function StudyIllustration() {
  return (
    <div className="face-study" aria-hidden="true">
      <i className="scan-corner tl" /><i className="scan-corner tr" />
      <i className="scan-corner bl" /><i className="scan-corner br" />
      <svg viewBox="0 0 150 180">
        <path d="M39 73c-10-52 8-62 36-62s46 10 36 62m-73-5c-14-6-12 22 0 25 4 37 22 55 37 55s33-18 37-55c12-3 14-31 0-25M52 139l-2 16-27 16m75-32 2 16 27 16M47 69q10-7 20 0m16 0q10-7 20 0M75 76l-5 25h10m-21 16q16 5 32 0M52 82h8m30 0h8" />
        <path strokeDasharray="2 4" d="M40 54h70M37 85h76M43 112h63M75 24v119M43 55l61 57M107 55l-62 57" />
        <g stroke="none"><circle cx="55" cy="82" r="2.5" /><circle cx="94" cy="82" r="2.5" /><circle cx="75" cy="102" r="2.5" /><circle cx="59" cy="117" r="2.5" /><circle cx="91" cy="117" r="2.5" /><circle cx="75" cy="137" r="2.5" /></g>
      </svg>
    </div>
  )
}
