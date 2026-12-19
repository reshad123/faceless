/* ═══════════════════════════ Vanished: photo pack → script → voice → review → render ═══════════════════════════ */
const VM = { id: null, p: null, job: null, timer: null, audio: null, open: new Set(), search: {} };
const vmApi = async (url, body) => {
  const r = await fetch(url, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  let j = {}; try { j = await r.json(); } catch (e) {}
  if (!r.ok || j.ok === false) throw new Error(j.error || `${r.status} ${r.statusText}`);
  return j;
};
const vmRoot = () => $("#vm-root");
const vmFile = (kind, rel) => `/api/vanished/${VM.id}/file/${kind}/${rel.split("/").map(encodeURIComponent).join("/")}`;

async function loadVanished() {
  try {
    const j = await vmApi("/api/vanished/projects");
    VM.job = j.job;
    if (VM.id) { await vmLoadProject(); } else { vmRenderList(j.projects); }
    vmPoll();
  } catch (e) { vmRoot().innerHTML = `<article class="card s24"><div class="vm-err">${esc(e.message)}</div></article>`; }
}
async function vmLoadProject() {
  const j = await vmApi(`/api/vanished/${VM.id}`);
  VM.p = j.project; vmRenderProject();
}
function vmPoll() {
  clearInterval(VM.timer);
  VM.timer = setInterval(async () => {
    if (!$("#view-vanished").classList.contains("active")) return;
    try {
      const j = await vmApi("/api/vanished/job"); const was = VM.job && VM.job.running; VM.job = j;
      vmRenderJob();
      if (was && !j.running && VM.id) { await vmLoadProject(); }
    } catch (e) {}
  }, 1500);
}

/* ---------- list ---------- */
function vmRenderList(list) {
  vmRoot().innerHTML = `
  <article class="card s24">
    <div class="card-label">Vanished videos</div>
    <p class="card-intro">Documentary-style “N ghost towns of …” videos. You give the state and the towns; the studio writes the script, finds free pictures with the photographer’s name already filled in, matches a picture to every line, and lets you review everything <b>before</b> anything is rendered.</p>
    <div class="vm-row">
      <input type="text" id="vm-state" placeholder="State, e.g. Montana" style="max-width:260px">
      <button class="btn btn-ghost" id="vm-sug">Suggest 6 towns</button>
      <input type="text" id="vm-min" value="15" style="max-width:80px" title="Target minutes (14 or more)"><span class="hint">minutes</span>
    </div>
    <div class="field"><div class="label">Towns <small>one per line (suggested or your own)</small></div><textarea id="vm-towns" rows="6" placeholder="Bannack&#10;Garnet&#10;Elkhorn"></textarea></div>
    <div class="vm-row" style="margin-top:12px"><button class="btn btn-white" id="vm-new">Create video</button></div>
    <div id="vm-err" class="vm-err" style="margin-top:8px"></div>
  </article>
  <article class="card s24"><div class="card-label">Your projects</div>
    <div style="display:grid;gap:8px">${list.length ? list.map(p => `<div class="vm-proj" data-id="${esc(p.id)}"><div><b>${esc(p.title || ("Ghost towns of " + p.state))}</b><div class="hint">${p.towns} towns · ${esc(Object.entries(p.stage || {}).map(([k, v]) => k + ":" + v).join(" · ") || "new")}</div></div><button class="btn btn-ghost btn-xs" data-del="${esc(p.id)}">Delete</button></div>`).join("") : '<div class="empty">No projects yet.</div>'}</div>
  </article>`;
  $("#vm-sug").onclick = async () => {
    const b = $("#vm-sug"); busy(b, true, "Asking…");
    try { const j = await vmApi("/api/vanished/suggest-towns", { state: $("#vm-state").value, n: 6 }); $("#vm-towns").value = j.towns.join("\n"); $("#vm-err").textContent = ""; }
    catch (e) { $("#vm-err").textContent = e.message; } busy(b, false);
  };
  $("#vm-new").onclick = async () => {
    try { const j = await vmApi("/api/vanished/new", { state: $("#vm-state").value, target_minutes: Math.max(14, +$("#vm-min").value || 15), towns: $("#vm-towns").value.split("\n") }); VM.id = j.id; await vmLoadProject(); }
    catch (e) { $("#vm-err").textContent = e.message; }
  };
  $$(".vm-proj").forEach(el => el.onclick = async ev => {
    if (ev.target.dataset.del) { if (confirm("Delete this project and all its files?")) { try { await vmApi(`/api/vanished/${ev.target.dataset.del}/delete`, {}); loadVanished(); } catch (e) { toast(e.message, "err"); } } return; }
    VM.id = el.dataset.id; await vmLoadProject();
  });
}

/* ---------- project ---------- */
function vmStage(p) {
  const s = p.stage || {}, ok = k => s[k] === "done";
  return [["1 Pictures", p.towns.length > 0 && p.towns.every(t => t.photos.length)], ["2 Script", p.sections.every(x => x.sentences.length)], ["3 Voice", ok("voice")], ["4 Cues", ok("plan")], ["5 Approved", p.approved], ["6 Video", ok("render")]];
}
function vmRenderProject() {
  const p = VM.p, busyNow = VM.job && VM.job.running, hasTowns = p.towns.length > 0;
  const steps = vmStage(p); const nowIdx = steps.findIndex(x => !x[1]);
  const ready = p.stage.voice === "done" && p.stage.plan === "done";
  const stale = ["voice", "plan"].some(k => p.stage[k] === "stale");
  const scripted = p.sections.every(x => x.sentences.length);
  const mins = p.audio && p.stage.voice === "done" ? p.audio.minutes : null;
  vmRoot().innerHTML = `
  <article class="card s24">
    <div class="card-label">Ghost towns of ${esc(p.state)}</div>
    <div class="card-tools"><button class="btn btn-ghost btn-xs" id="vm-back">All projects</button></div>
    <div class="vm-steps">${steps.map((x, i) => `<span class="vm-step ${x[1] ? "done" : i === nowIdx ? "now" : ""}">${esc(x[0])}</span>`).join("")}</div>
    <div id="vm-job"></div>
    ${(p.warnings || []).map(w => `<div class="vm-warn">⚠ ${esc(w)}</div>`).join("")}
  </article>

  <article class="card s24"><div class="card-label"><span class="num">1</span>Towns &amp; pictures</div>
    <p class="card-intro">Press “Find pictures” to get free photos from Wikimedia Commons: the photographer’s name and licence go into the red SOURCE box automatically. You can search for more, add your own images (drag them in), or paste an image link. A picture with no credit shows no SOURCE box.</p>
    <div class="vm-row" style="margin-bottom:12px">
      <input type="text" id="vm-newtown" placeholder="Add a town" style="max-width:220px"><button class="btn btn-ghost btn-sm" id="vm-addtown">Add town</button>
      <button class="btn btn-white btn-sm" id="vm-findall" ${busyNow ? "disabled" : ""}>Find pictures for all towns</button>
    </div>
    ${p.towns.map((t, i) => vmTownHtml(p, t, i)).join("")}
    <details class="vm-sec"><summary>Advanced: I already have a zip of photos <small>one folder per town, credits.txt</small></summary>
      <div class="vm-row" style="margin-top:10px"><input type="file" id="vm-zip" accept=".zip"><button class="btn btn-ghost btn-sm" id="vm-up" ${busyNow ? "disabled" : ""}>Upload zip</button>
      <input type="text" id="vm-path" placeholder="or a folder path on this computer" style="max-width:300px"><button class="btn btn-ghost btn-sm" id="vm-use" ${busyNow ? "disabled" : ""}>Use folder</button></div></details>
  </article>

  ${hasTowns ? `
  <article class="card s24"><div class="card-label"><span class="num">2</span>Make the script and voice</div>
    <p class="card-intro">Writes each chapter from Wikipedia notes, voices it, checks the real length (minimum ${p.min_minutes} min), finds any missing pictures, matches a picture to every line and plans the cues. It then <b>stops</b> so you can look at everything. Nothing is rendered yet.</p>
    <div class="vm-row">
      <label class="hint">Voice engine</label>
      <select id="vm-eng" style="max-width:190px"><option value="gemini">Gemini (Charon)</option><option value="edge">Edge (free fallback)</option><option value="draft">Draft (tone, no speech: test only)</option></select>
      <label class="hint">voice</label><input type="text" id="vm-voice" style="max-width:130px">
      <label class="hint">target min</label><input type="text" id="vm-tmin" style="max-width:70px">
      <label class="hint">lines per voice request</label><input type="text" id="vm-chunk" style="max-width:60px" title="0 = one line at a time. More lines per request saves free-tier quota but is less exact.">
      <button class="btn btn-ghost btn-sm" id="vm-save-set">Save settings</button>
    </div>
    <div class="field"><div class="label">Delivery style <small>sent to the voice model</small></div><input type="text" id="vm-style"></div>
    <div class="vm-row" style="margin-top:14px">
      <button class="btn btn-white" id="vm-prep" ${busyNow ? "disabled" : ""}>${scripted ? (ready && !stale ? "Run again (uses saved voice)" : "Update voice & cues") : "Write script, voice it, plan cues"}</button>
    </div>
  </article>` : ""}

  ${scripted ? vmReviewHtml(p, mins, ready && !stale) : ""}
  ${p.result ? vmResultHtml(p) : ""}`;
  vmBind(); vmRenderJob();
}

function vmReviewHtml(p, mins, ready) {
  const towns = p.towns;
  return `
  <article class="card s24"><div class="card-label"><span class="num">3</span>Review</div>
    <div class="vm-row" style="margin-bottom:10px">
      <b style="font-size:20px">${mins ? mins.toFixed(1) + " min" : (p.est_minutes ? "≈" + p.est_minutes.toFixed(1) + " min (estimate, no voice yet)" : "")}</b>
      ${mins ? `<span class="vm-chip ${mins < p.min_minutes ? "warn" : ""}">${mins >= p.min_minutes ? "meets the " + p.min_minutes + "-min minimum" : "under the " + p.min_minutes + "-min minimum"}</span>` : ""}
      ${p.stage.voice === "stale" || p.stage.plan === "stale" ? `<span class="vm-chip warn">edited: press “Update voice & cues”</span>` : ""}
    </div>
    <div class="field"><div class="label">Video title</div>
      <input type="text" id="vm-title" value="${esc(p.title)}">
      ${(p.title_options || []).length ? `<div class="hint" style="margin-top:6px">Ideas: ${p.title_options.map(t => `<a class="link" href="#" data-title="${esc(t)}">${esc(t)}</a>`).join(" · ")}</div>` : ""}
    </div>
    <div class="field"><div class="label">Pronunciation fixes <small>word = how it should sound, one per line</small></div>
      <textarea id="vm-pron" rows="3">${esc(Object.entries(p.pronounce || {}).map(([k, v]) => k + " = " + v).join("\n"))}</textarea>
      <div><button class="btn btn-ghost btn-xs" id="vm-save-pron" style="margin-top:6px">Save pronunciations</button></div>
    </div>
    ${towns.some(t => t.uncertain.length || t.shortfall) ? `<div class="vm-warn" style="margin-top:12px"><b>Check before publishing</b>${towns.map(t => (t.uncertain.length || t.shortfall) ? `<div>${esc(t.name)}: ${esc(t.shortfall ? t.shortfall + " " : "")}${t.uncertain.map(u => esc(u)).join(" · ")}</div>` : "").join("")}</div>` : ""}
    ${(p.plan && p.plan.warnings || []).map(w => `<div class="vm-warn">⚠ ${esc(w)}</div>`).join("")}
  </article>

  <article class="card s24"><div class="card-label">Chapters — script &amp; audio</div>
    <p class="card-intro">Edit any line, then press “Save text”. Press “Update voice &amp; cues” above to re-voice only the lines you changed. ▶ plays the voiced line.</p>
    ${p.sections.map(s => vmSectionHtml(p, s)).join("")}
  </article>

  ${p.plan ? `<article class="card s24"><div class="card-label">Cue sheet &amp; chapter cards</div>
    <p class="card-intro">Which picture appears at which line, and the facts on each chapter card.</p>
    ${p.plan.sections.map((s, i) => `<details class="vm-sec"><summary>${esc(s.title.toString().replace(/^\w/, c => c).toLowerCase().replace(/(^|\s)\w/g, c => c.toUpperCase()))} <small>${s.shots.length} pictures · ${s.overlays.length} overlays</small></summary>
      <div>${s.shots.map(x => `<span class="vm-chip">line ${x.sentence + 1} · ${esc(x.code)} · ${esc(x.layout)}/${esc(x.move)}</span>`).join("")}</div>
      <div style="margin-top:6px">${s.overlays.map(x => `<span class="vm-chip warn">line ${x.sentence + 1} · ${esc(x.kind)}${x.kw && (x.kw.text || x.kw.label) ? ": " + esc(x.kw.text || x.kw.label) : ""}</span>`).join("")}</div>
      ${i > 0 && i <= p.towns.length && p.cards ? `<div class="hint" style="margin-top:6px">Card: ${esc(JSON.stringify(Object.values(p.cards)[i - 1]))}</div>` : ""}</details>`).join("")}
  </article>` : ""}

  <article class="card s24"><div class="card-label"><span class="num">4</span>Approve &amp; render</div>
    <p class="card-intro">When the script, the voice, the pictures and the credits look right, approve. Rendering takes a long time (roughly one hour of work per ten minutes of video, on two processor cores). It can be stopped and resumed.</p>
    <div class="vm-row">
      ${p.approved ? `<span class="vm-chip" style="color:var(--green)">approved</span><button class="btn btn-ghost" id="vm-unapprove">Un-approve</button>` : `<button class="btn btn-ghost" id="vm-approve" ${ready ? "" : "disabled"}>I have checked everything: approve</button>`}
      <button class="btn btn-green btn-lg" id="vm-render" ${p.approved && !(VM.job && VM.job.running) ? "" : "disabled"}>Render the video</button>
    </div>
    ${ready ? "" : `<p class="hint" style="margin-top:8px">Approval unlocks once the voice and cues are up to date.</p>`}
  </article>`;
}

function vmSectionHtml(p, s) {
  const town = s.kind === "town" ? p.towns[s.index - 1] : null;
  const dur = p.audio && p.audio.per_section ? p.audio.per_section[s.index] : null;
  return `<details class="vm-sec" data-k="s${s.index}" ${VM.open.has("s" + s.index) ? "open" : ""}><summary>${esc(s.title.charAt(0) + s.title.slice(1).toLowerCase())}
    <small>${s.sentences.length} lines${dur ? " · " + clock(dur) : ""}${town ? " · " + esc(town.county || "") : ""}</small></summary>
    <div style="margin-top:10px" data-sec="${s.index}">
    ${(() => { let cur = null; return s.sentences.map((x, j) => { const code = town && town.assign[String(j)] ? town.assign[String(j)] : null; const shown = code || cur; cur = shown; return vmLineHtml(p, s, town, x, j, code, shown); }).join(""); })()}
    <div class="vm-row"><button class="btn btn-ghost btn-sm" data-save="${s.index}">Save text</button>
      ${town ? `<button class="btn btn-ghost btn-sm" data-redo="${s.index - 1}">Redo chapter</button><button class="btn btn-ghost btn-xs" data-mv="${s.index - 1}:-1">↑</button><button class="btn btn-ghost btn-xs" data-mv="${s.index - 1}:1">↓</button>` : ""}</div>
    ${vmNotesHtml(town, s)}
    </div></details>`;
}
function vmNotesHtml(town, s) {
  return town ? `<div class="field" style="margin-top:10px"><div class="label">Your facts for this town <small>trusted; used when you press “Redo chapter”</small></div><textarea rows="2" data-notes="${s.index - 1}">${esc(town.notes || "")}</textarea></div>
      ${town.sources.length ? `<div class="hint">Notes from: ${town.sources.map(x => `<a class="link" target="_blank" href="${esc(x.url)}">${esc(x.title)}</a>`).join(" · ")}</div>` : `<div class="hint">No Wikipedia notes were found for this town: the script is written only from what is certain, or from “Your facts”.</div>`}` : "";
}
function vmLineHtml(p, s, town, x, j, code, shown) {
  const ph = town && shown ? town.photos.find(q => q.code === shown) : null;
  const folder = town ? town.folder : null;
  const pic = town ? `<div class="vm-linepic">${ph ? `<img loading="lazy" src="${vmFile("thumb", folder + "/" + ph.code + ".jpg")}" alt="">` : `<div class="vm-nopic">no picture</div>`}
      <select data-assign="${s.index - 1}:${j}"><option value="">${j === 0 ? "first picture" : "keep previous"}</option>${town.photos.map(q => `<option value="${esc(q.code)}" ${q.code === code ? "selected" : ""}>${esc(q.code)}${q.caption ? " · " + esc(q.caption.slice(0, 28)) : ""}</option>`).join("")}</select>
      ${ph ? `<div class="hint">${ph.name ? "SOURCE: " + esc(ph.name) : "no credit: no SOURCE box"}</div>` : ""}</div>` : "";
  return `<div class="vm-sent" data-j="${j}">
      <button class="vm-play" data-play="s${s.index}_${String(j).padStart(2, "0")}" ${s.audio[j] ? "" : "disabled"}>▶</button>
      <div><textarea rows="2">${esc(x.t)}</textarea>${["stamp", "slam"].filter(k => x[k]).map(k => `<span class="vm-chip warn">${k}: ${esc(x[k])}</span>`).join("")}${x.counter ? `<span class="vm-chip warn">counter: ${esc(x.counter.label)} → ${x.counter.to}</span>` : ""}</div>
      <input type="number" step="0.1" min="0.3" max="1.4" value="${x.pause}" title="pause after the line (seconds)">${pic}</div>`;
}
function vmTownHtml(p, t, i) {
  const st = VM.search[i];
  return `<details class="vm-sec" data-k="tw${i}" ${VM.open.has("tw" + i) || !t.photos.length ? "open" : ""}><summary>${esc(t.name)} <small>${t.photos.length} ${t.photos.length === 1 ? "picture" : "pictures"} · ${t.photos.filter(x => x.name).length} credited${t.photos.length ? "" : " · needs pictures"}</small></summary>
    <div class="vm-row" style="margin:10px 0">
      <button class="btn btn-ghost btn-sm" data-find="${i}">Find pictures</button>
      <input type="text" data-q="${i}" placeholder="search Wikimedia Commons, e.g. ${esc(t.name)} church" style="max-width:300px" value="${esc(st ? st.q : "")}">
      <button class="btn btn-ghost btn-sm" data-search="${i}">Search</button>
      <button class="btn btn-ghost btn-xs" data-rmtown="${i}" title="Remove this town">Remove town</button>
    </div>
    ${st ? `<div class="vm-grid" style="margin-bottom:12px">${st.results.length ? st.results.map((c, k) => `<div class="vm-photo"><img loading="lazy" src="${esc(c.thumb)}" alt="">
        <div class="hint">${esc(c.caption.slice(0, 70))}</div><div class="hint">© ${esc(c.author)} · ${esc(c.license)}</div>
        <button class="btn btn-ghost btn-xs" data-addc="${i}:${k}" ${c.added ? "disabled" : ""}>${c.added ? "Added" : "Add"}</button></div>`).join("") : '<div class="hint">Nothing found. Try other words.</div>'}</div>` : ""}
    <div class="vm-drop" data-drop="${i}">Drop your own images here, or <label class="link" style="cursor:pointer">choose files<input type="file" accept="image/*" multiple hidden data-files="${i}"></label>
      <span class="vm-row" style="margin-top:8px"><input type="text" data-url="${i}" placeholder="…or paste an image link (https://…)" style="max-width:380px"><button class="btn btn-ghost btn-xs" data-addurl="${i}">Add link</button></span></div>
    <div class="vm-grid" style="margin-top:10px">${t.photos.map(ph => vmPhotoHtml(t.folder, ph)).join("")}</div></details>`;
}
function vmPhotoHtml(folder, ph) {
  return `<div class="vm-photo ${ph.name ? "" : "nocred"}" data-code="${esc(ph.code)}">
    <img loading="lazy" src="${vmFile("thumb", folder + "/" + ph.code + ".jpg")}" alt="">
    <div class="vm-row" style="justify-content:space-between"><b class="mono">${esc(ph.code)}</b><button class="btn btn-ghost btn-xs" data-rm="${esc(ph.code)}" title="Remove this picture">✕</button></div>
    <input type="text" placeholder="Author / owner" value="${esc(ph.name)}" data-c="name"><input type="text" placeholder="Source (optional)" value="${esc(ph.source)}" data-c="source"></div>`;
}
function vmResultHtml(p) {
  const r = p.result, base = f => vmFile("final", f.replace(/^final\//, ""));
  return `<article class="card s24"><div class="card-label">Finished video</div>
    <video controls preload="metadata" style="width:100%;max-width:960px;border-radius:12px;background:#000" src="${base(r.video)}"></video>
    <div class="vm-row" style="margin-top:12px">${[["video", "Video (.mp4)"], ["thumbnail", "Thumbnail"], ["srt", "Subtitles (.srt)"], ["chapters", "Chapters"], ["description", "Description + credits"]].map(([k, l]) => `<a class="btn btn-ghost btn-sm" href="${base(r[k])}" download>${l}</a>`).join("")}</div>
    <p class="hint" style="margin-top:8px">Files are also on disk in <span class="mono">output/vanished/${esc(p.id)}/final/</span>.</p></article>`;
}

function vmRenderJob() {
  const box = $("#vm-job"); if (!box) return;
  const j = VM.job; if (!j || !j.id || j.id !== VM.id || (!j.running && !j.error && !j.log.length)) { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="vm-row" style="margin-bottom:6px"><b>${j.running ? "Working: " + esc(j.step) : j.error ? "Stopped with a problem" : "Last job finished"}</b>
    ${j.running ? `<button class="btn btn-red btn-xs" id="vm-stop">Stop</button>` : ""}</div>
    ${j.error ? `<div class="vm-err">${esc(j.error)}</div>` : ""}<div class="vm-log" id="vm-logbox">${esc(j.log.slice(-60).join("\n"))}</div>`;
  const lb = $("#vm-logbox"); lb.scrollTop = lb.scrollHeight;
  const st = $("#vm-stop"); if (st) st.onclick = () => vmApi("/api/vanished/stop", {}).catch(e => toast(e.message, "err"));
  ["vm-up", "vm-use", "vm-prep", "vm-render", "vm-findall"].forEach(i => { const b = document.getElementById(i); if (b && j.running) b.disabled = true; });
}

function vmBind() {
  const p = VM.p, B = (id, fn) => { const e = document.getElementById(id); if (e) e.onclick = fn; };
  const run = async (url, body, okmsg) => { try { await vmApi(url, body); if (okmsg) toast(okmsg); VM.job = (await vmApi("/api/vanished/job")); vmRenderJob(); } catch (e) { toast(e.message, "err"); } };
  const edit = async body => { try { await vmApi(`/api/vanished/${VM.id}/edit`, body); await vmLoadProject(); } catch (e) { toast(e.message, "err"); } };
  B("vm-back", () => { VM.id = null; VM.p = null; loadVanished(); });
  B("vm-up", async () => {
    const f = $("#vm-zip").files[0]; if (!f) { toast("Choose a .zip first.", "err"); return; }
    VM.job = { running: true, id: VM.id, step: "Uploading " + f.name, log: ["Uploading…"], error: null }; vmRenderJob();
    try {   // raw body with a JSON content-type: the studio's local-only guard only accepts JSON requests
      const r = await fetch(`/api/vanished/${VM.id}/upload`, { method: "POST", headers: { "Content-Type": "application/json" }, body: f });
      const j = await r.json(); if (!r.ok || j.ok === false) throw new Error(j.error || r.statusText);
    } catch (e) { toast(e.message, "err"); }
    VM.job = await vmApi("/api/vanished/job"); vmRenderJob();
  });
  B("vm-use", () => run(`/api/vanished/${VM.id}/folder`, { path: $("#vm-path").value }));
  const eng = $("#vm-eng"); if (eng) {
    eng.value = p.voice.engine; $("#vm-voice").value = p.voice.voice; $("#vm-tmin").value = p.target_minutes; $("#vm-chunk").value = p.voice.chunk || 0; $("#vm-style").value = p.voice.style;
    B("vm-save-set", () => edit({ op: "settings", target_minutes: +$("#vm-tmin").value || 15, voice: { engine: eng.value, voice: $("#vm-voice").value.trim() || "Charon", style: $("#vm-style").value, chunk: +$("#vm-chunk").value || 0 } }));
  }
  B("vm-addtown", () => { const v = $("#vm-newtown").value.trim(); if (v) edit({ op: "add_town", name: v }); });
  B("vm-findall", () => run(`/api/vanished/${VM.id}/step`, { step: "pictures" }));
  $$("[data-find]").forEach(b => b.onclick = () => run(`/api/vanished/${VM.id}/step`, { step: "pictures", town: +b.dataset.find }));
  $$("[data-rmtown]").forEach(b => b.onclick = () => { if (confirm("Remove this town and its pictures? Every chapter must then be rewritten.")) edit({ op: "remove_town", index: +b.dataset.rmtown }); });
  $$("[data-search]").forEach(b => b.onclick = async () => {
    const i = +b.dataset.search, q = $(`[data-q="${i}"]`).value; busy(b, true, "Searching…");
    try { const j = await vmApi(`/api/vanished/${VM.id}/search`, { town: i, query: q }); VM.search[i] = { q, results: j.results }; VM.open.add("tw" + i); vmRenderProject(); }
    catch (e) { toast(e.message, "err"); busy(b, false); }
  });
  $$("[data-addc]").forEach(b => b.onclick = async () => {
    const [i, k] = b.dataset.addc.split(":").map(Number), c = VM.search[i].results[k]; busy(b, true, "Adding…");
    try { await vmApi(`/api/vanished/${VM.id}/add-candidate`, { town: i, candidate: c }); c.added = true; VM.open.add("tw" + i); await vmLoadProject(); }
    catch (e) { toast(e.message, "err"); busy(b, false); }
  });
  const upload = async (i, files) => {
    VM.open.add("tw" + i);
    for (const f of files) {
      if (!f.type.startsWith("image/")) { toast(f.name + " is not an image", "err"); continue; }
      try {
        const r = await fetch(`/api/vanished/${VM.id}/image?town=${i}&file=${encodeURIComponent(f.name)}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: f });
        const j = await r.json(); if (!r.ok || j.ok === false) throw new Error(j.error || r.statusText);
      } catch (e) { toast(f.name + ": " + e.message, "err"); }
    }
    await vmLoadProject(); toast("Added. Fill in the credit under each new picture (or leave it empty for no SOURCE box).");
  };
  $$("[data-files]").forEach(inp => inp.onchange = () => upload(+inp.dataset.files, [...inp.files]));
  $$("[data-drop]").forEach(z => {
    z.ondragover = e => { e.preventDefault(); z.classList.add("over"); }; z.ondragleave = () => z.classList.remove("over");
    z.ondrop = e => { e.preventDefault(); z.classList.remove("over"); upload(+z.dataset.drop, [...e.dataTransfer.files]); };
  });
  $$("[data-addurl]").forEach(b => b.onclick = async () => {
    const i = +b.dataset.addurl, u = $(`[data-url="${i}"]`).value.trim(); if (!u) return; busy(b, true, "Downloading…");
    try { await vmApi(`/api/vanished/${VM.id}/image-url`, { town: i, url: u }); VM.open.add("tw" + i); await vmLoadProject(); toast("Added. Fill in the credit under the new picture."); }
    catch (e) { toast(e.message, "err"); busy(b, false); }
  });
  $$("[data-assign]").forEach(sel => sel.onchange = () => { const [ti, j] = sel.dataset.assign.split(":").map(Number); edit({ op: "assign", town: ti, line: j, code: sel.value || null }); });
  B("vm-prep", () => run(`/api/vanished/${VM.id}/step`, { step: "prepare" }));
  B("vm-approve", () => edit({ op: "approve", approved: true }));
  B("vm-unapprove", () => edit({ op: "approve", approved: false }));
  B("vm-render", () => { if (confirm("Start rendering? This takes a long time and uses the computer heavily.")) run(`/api/vanished/${VM.id}/step`, { step: "render" }); });
  B("vm-save-pron", () => {
    const t = {}; $("#vm-pron").value.split("\n").forEach(l => { const i = l.indexOf("="); if (i > 0) t[l.slice(0, i).trim()] = l.slice(i + 1).trim(); });
    edit({ op: "pronounce", table: t });
  });
  const ti = $("#vm-title"); if (ti) ti.onchange = () => edit({ op: "title", title: ti.value });
  $$("[data-title]").forEach(a => a.onclick = e => { e.preventDefault(); edit({ op: "title", title: a.dataset.title }); });
  $$("details.vm-sec").forEach(d => d.addEventListener("toggle", () => { const k = d.dataset.k; if (!k) return; d.open ? VM.open.add(k) : VM.open.delete(k); }));
  $$("[data-play]").forEach(b => b.onclick = () => {
    if (VM.audio) VM.audio.pause();
    VM.audio = new Audio(vmFile("audio", b.dataset.play + ".wav") + "?t=" + Date.now()); VM.audio.play().catch(() => toast("Could not play this line.", "err"));
  });
  $$("[data-save]").forEach(b => b.onclick = () => {
    const i = +b.dataset.save, sec = p.sections[i], box = b.closest("[data-sec]");
    const sents = $$(".vm-sent", box).map((row, j) => ({ ...sec.sentences[j], t: $("textarea", row).value.trim(), pause: +$("input", row).value || 0.6 })).filter(x => x.t);
    edit({ op: "sentences", section: i, sentences: sents });
  });
  $$("[data-redo]").forEach(b => b.onclick = async () => {
    const i = +b.dataset.redo, n = $(`[data-notes="${i}"]`);
    if (!confirm("Rewrite this chapter from scratch? Your edits to it are replaced.")) return;
    try { if (n && n.value !== (p.towns[i].notes || "")) await vmApi(`/api/vanished/${VM.id}/edit`, { op: "town", index: i, notes: n.value }); await vmApi(`/api/vanished/${VM.id}/step`, { step: "redo", town: i }); VM.job = await vmApi("/api/vanished/job"); vmRenderJob(); } catch (e) { toast(e.message, "err"); }
  });
  $$("[data-notes]").forEach(t => t.onchange = () => edit({ op: "town", index: +t.dataset.notes, notes: t.value }));
  $$("[data-mv]").forEach(b => b.onclick = () => { if (confirm("Moving a town means every chapter must be rewritten (each one ends by teasing the next town). Continue?")) { const [i, d] = b.dataset.mv.split(":").map(Number); edit({ op: "move_town", index: i, dir: d }); } });
  $$("[data-rm]").forEach(b => b.onclick = () => edit({ op: "photo_remove", code: b.dataset.rm }));
  $$(".vm-photo input").forEach(inp => inp.onchange = () => {
    const card = inp.closest(".vm-photo"), n = $('[data-c="name"]', card).value, s = $('[data-c="source"]', card).value;
    vmApi(`/api/vanished/${VM.id}/edit`, { op: "credit", code: card.dataset.code, name: n, source: s }).then(async () => { card.classList.toggle("nocred", !n.trim()); if (VM.p.approved || VM.p.result) { await vmLoadProject(); toast("Credit changed: approve again before rendering."); } }).catch(e => toast(e.message, "err"));
  });
}
