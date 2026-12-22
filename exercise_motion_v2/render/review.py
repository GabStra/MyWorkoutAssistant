"""Write a local synchronized review of complete three-view capture directories."""
from __future__ import annotations

import hashlib
import json
import math
from html import escape
from pathlib import Path

from .legacy import VIEWS


def _capture_clock(directory: Path, frames: int, loop: bool) -> list[float]:
    """Check all views against the recorded clock, including repeated wrap keys."""
    manifest = json.loads((directory / "manifest.json").read_text())
    images = json.loads((directory / "images.json").read_text())
    cursors = images["cursors"]
    if frames < 2 or len(cursors) != frames + (6 if loop else 0) or cursors[:frames] != list(range(frames)):
        raise ValueError("incomplete playback clock")
    if loop and (cursors[-2:] != [0, 1] or not all(a < b for a, b in zip(
            cursors[frames - 1:-2], cursors[frames:-2] + [frames]))):
        raise ValueError("invalid wrap clock")
    for view in VIEWS:
        for i, cursor in enumerate(cursors):
            key = f"{view}{i:02}"
            name = key + ".png"
            path = directory / name
            if name not in manifest or not path.is_file() or key not in images["hashes"]:
                raise ValueError(f"incomplete playback capture: {name}")
            row = manifest[name]
            if row["view"] != view or row["cursor"] != cursor:
                raise ValueError(f"inconsistent playback clock: {name}")
            if row["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest():
                raise ValueError(f"changed playback capture: {name}")
            if loop and i >= len(cursors) - 2 and images["hashes"][key] != images["hashes"][f"{view}{cursor:02}"]:
                raise ValueError(f"{view} playback changed after wrap")
    return cursors


def write_review(directory: Path, payload: dict) -> Path:
    """Play captured poses on the playback clock. Keep source exposures separate from playback time."""
    frames = len(payload["frames"])
    loop = payload["loop"]["enabled"]
    fps = float(payload["fps"])
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("invalid playback frame rate")
    cursors = _capture_clock(directory, frames, loop)
    source = [(int(f["sourceFrameIndex"]), float(f["sourceTimeSec"])) for f in payload["frames"]]
    title = escape(payload.get("title", "Motion review"))
    figures = "".join(f'<figure><img id="{v}" src="{v}00.png" alt="{v}"><figcaption>{v.title()}</figcaption></figure>'
                      for v in VIEWS)
    settings = json.dumps(dict(fps=fps, frames=frames, loop=loop, views=list(VIEWS), cursors=cursors,
                               source=source), allow_nan=False)
    seam = '<button id="seam">Inspect wrap</button>' if loop else ""
    output = directory / "review.html"
    output.write_text(f"""<!doctype html><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{{margin:4vw auto;max-width:1450px;padding:0 3vw;font:16px system-ui;color:#162636;background:#f7f9fb}}
h1{{font-size:clamp(16px,2.4vw,32px);overflow-wrap:anywhere}}section,nav{{display:flex;align-items:center;gap:12px}}
figure{{margin:0;flex:1;min-width:0;text-align:center}}img{{display:block;width:100%;aspect-ratio:560/520}}
nav{{margin-top:20px;flex-wrap:wrap}}input{{flex:1;min-width:100px;accent-color:#c94707}}
button,select{{background:#163855;color:white;padding:10px 14px;border:0;border-radius:6px;cursor:pointer}}
button:disabled{{opacity:.45;cursor:default}}output{{display:block;margin:14px 0;font-variant-numeric:tabular-nums}}
p{{color:#465969}}button:focus-visible,select:focus-visible{{outline:3px solid #c94707}}
</style>
<h1>{title}</h1><section>{figures}</section>
<nav aria-label="Playback"><button id="play">Play</button>
<select id="speed" aria-label="Speed"><option value="1">1×</option><option value=".5">½×</option>
<option value=".25">¼×</option><option value=".1">⅒×</option></select>
<button id="prev" aria-label="Previous capture">←</button>
<input id="seek" aria-label="Capture" type="range" min="0" max="{len(cursors)-1}" value="0">
<button id="next" aria-label="Next capture">→</button></nav>
<output id="position"></output>
<nav aria-label="Compare poses"><button id="first">Start</button><button id="quarter">25%</button>
<button id="half">50%</button><button id="third">75%</button><button id="last">Last key</button>{seam}
<button id="pin">Pin pose</button><button id="swap" disabled>Compare</button></nav>
<p>Pin a pose, move to another capture and use Compare to alternate between them.</p>
<script type="module">
const {{fps,frames,loop,views,cursors,source}}={settings};
const el=id=>document.getElementById(id);
const play=el('play'),seek=el('seek'),speed=el('speed'),swap=el('swap');
const images=views.map(v=>cursors.map((_,i)=>{{
  const img=new Image(); img.src=v+String(i).padStart(2,'0')+'.png'; return img;
}}));
const exposure=i=>'source '+source[i][0]+' · '+source[i][1].toFixed(3)+' s';
const repeated=cursors.length-2;
function show(i){{
  views.forEach((v,k)=>el(v).src=images[k][i].src);
  seek.value=i;
  const c=cursors[i];
  const label=i<frames?'Key '+c:i>=repeated?'Repeated key '+c:'Wrap '+c;
  const origin=Number.isInteger(c)?exposure(c):exposure(frames-1)+' → '+exposure(0);
  el('position').textContent=label+' · '+origin;
  el('prev').disabled=i===0;
  el('next').disabled=i===cursors.length-1;
}}
let request=null, start, offset, rate, pinned=null;
function pause(){{
  if(request!==null)cancelAnimationFrame(request);
  request=null; play.textContent='Play';
}}
function jump(i){{pause();show(i);}}
function tick(now){{
  const t=offset+Math.max(0,now-start)*fps*rate/1000;
  if(!loop && t>=frames-1){{jump(frames-1);return;}}
  const c=t%frames;
  let i=Math.floor(c);
  // Repeated keys replace 0 and 1 after crossing the seam. They add no time.
  if(loop && i===frames-1)while(i+1<repeated && cursors[i+1]<=c)i++;
  if(loop && t>=frames && i<2)i+=repeated;
  if(i!==Number(seek.value))show(i);
  request=requestAnimationFrame(tick);
}}
function resume(){{
  const i=Number(seek.value);
  offset=loop && i>=repeated?frames+cursors[i]:cursors[i];
  if(!loop && offset===frames-1)offset=0;
  rate=Number(speed.value); start=performance.now(); play.textContent='Pause';
  request=requestAnimationFrame(tick);
}}
play.onclick=()=>request===null?resume():pause();
speed.onchange=()=>{{if(request!==null){{pause();resume();}}}};
seek.oninput=()=>jump(Number(seek.value));
el('prev').onclick=()=>jump(Math.max(0,Number(seek.value)-1));
el('next').onclick=()=>jump(Math.min(cursors.length-1,Number(seek.value)+1));
for(const [i,id] of ['first','quarter','half','third','last'].entries())
  el(id).onclick=()=>jump(Math.min(frames-1,Math.round((loop?frames:frames-1)*i/4)));
if(loop)el('seam').onclick=()=>{{jump(frames-1);speed.value='.1';}};
function pin(i){{pinned=i;swap.disabled=false;swap.textContent='Compare with '+cursors[i];}}
el('pin').onclick=()=>{{pause();pin(Number(seek.value));}};
swap.onclick=()=>{{const i=pinned;pin(Number(seek.value));jump(i);}};
show(0);
</script>""")
    return output
