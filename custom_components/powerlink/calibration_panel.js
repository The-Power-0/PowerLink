/* Shared admin-only calibration panel and Lovelace card. No idle polling. */
const API = "/api/powerlink/v1/calibration";
const CARD = "custom:powerlink-calibration-card";
const VIEW = "powerlink-calibration";
const signed = value => (value > 0 ? "+" : "") + value + " ms";

function appendCalibrationView(config) {
  if (!config || !Array.isArray(config.views) || config.strategy)
    throw new Error("Take control of this dashboard in Home Assistant first.");
  const existing = config.views.find(view => view?.path === VIEW);
  if (existing) {
    if (existing.type === "panel" && existing.cards?.length === 1 && existing.cards[0].type === CARD)
      return {config, added:false};
    throw new Error("A different tab already uses powerlink-calibration. Rename that tab or add the card manually.");
  }
  return {config:{...config, views:[...config.views,
    {title:"A/V Calibration", path:VIEW, icon:"mdi:sync", type:"panel", cards:[{type:CARD}]}]}, added:true};
}

class PowerLinkCalibration extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
    this.busy = false;
    this.loaded = false;
    this.verifying = null;
    this.previewSent = false;
  }
  $ = id => this.shadowRoot.getElementById(id);
  set hass(value) {
    this._hass = value;
    if (this.$("menu")) this.$("menu").hass = value;
    if (this.isConnected && !this.loaded && this._hass?.fetchWithAuth) {
      this.loaded = true;
      this.refresh().catch(e => this.status(e.message, true));
    }
  }
  set narrow(v) { if (this.$("menu")) this.$("menu").narrow = v; }
  connectedCallback() {
    if (!this.$("device")) this.build();
    if (this._hass) this.hass = this._hass;
  }
  disconnectedCallback() {
    this.verifying = null;
    this.releaseFile();
    this.loaded = false;
  }
  releaseFile(clearInput=true) {
    this.file = null; this.result = null; this.previewSent = false;
    if (this.$("file")) {
      if (clearInput) this.$("file").value = "";
      this.$("result").hidden = true;
      this.sync();
    }
  }
  build() {
    this.shadowRoot.innerHTML = `
      <style>
      :host{display:block;box-sizing:border-box;color:var(--primary-text-color);font-family:var(--ha-card-font-family,inherit)}
      *{box-sizing:border-box}[hidden]{display:none!important}
      header{display:flex;align-items:center;gap:12px;flex-wrap:wrap;padding:12px 20px;border-bottom:1px solid var(--divider-color)}
      :host([embedded]) header ha-menu-button{display:none}
      header h1{font-size:20px;font-weight:600;flex:1;margin:0}
      main{max-width:900px;margin:auto;padding:16px;display:grid;gap:14px}
      section{background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:14px;padding:18px}
      h2{margin:0 0 12px;font-size:18px}p{margin:8px 0;line-height:1.5}
      label{display:grid;gap:6px;font-size:14px;color:var(--secondary-text-color)}
      .fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
      select,input,button{font:inherit;min-height:40px;border-radius:8px;border:1px solid var(--divider-color);padding:8px;color:var(--primary-text-color);background:var(--card-background-color)}
      button{cursor:pointer;font-weight:600}button:disabled{opacity:.45;cursor:not-allowed}
      button.primary{background:var(--primary-color);color:var(--text-primary-color,#fff);border:0}
      input[type=range]{width:100%}input[type=checkbox]{min-height:auto}
      .actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:12px}
      .muted{color:var(--secondary-text-color);font-size:14px}
      #status,#placementStatus{white-space:pre-wrap;overflow-wrap:anywhere}.error{color:var(--error-color,#d32f2f)}
      .metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(132px,1fr));gap:10px}
      .metric{background:var(--secondary-background-color);border-radius:10px;padding:12px}
      .metric strong{display:block;font-size:22px;margin-top:6px}
      dialog{max-width:calc(100vw - 28px);width:420px;border:1px solid var(--divider-color);border-radius:14px;background:var(--card-background-color);color:var(--primary-text-color);padding:20px}
      dialog::backdrop{background:#0008}
      </style>
      <header><ha-menu-button id="menu"></ha-menu-button><h1>PowerLink · Auto Sync 2</h1>
        <button id="placement">Add to dashboard</button><button id="sidebar">Hide standalone entry</button><button id="refresh">Refresh devices</button></header>
      <main>
        <section><h2>Record the timing test</h2>
          <p>On PowerPlay 2.4 or later, open Settings → Audio/video synchronization. Select Reset to 0 for a new calibration, then Record fullscreen. Sit where you normally watch; record the entire white outline and audible chirps for 15–25 seconds.</p>
          <p class="muted">Standard 60 FPS is recommended; original real-time 30/120/240 FPS and MOV/MP4 (including HEVC) are supported. No ruler points or browser video preview required. Brief pauses when the timing test loops are handled automatically. Export the unmodified original from Photos to Files; altered slow-motion timelines are rejected rather than guessed. High-FPS analysis runs locally after upload and may take a few minutes.</p>
          <div class="fields">
            <label>Fire TV<select id="device"></select></label>
            <label>Audio mode<select id="mode"><option value="pcm">Standard PCM</option><option value="pro_logic">Pro Logic</option></select></label>
            <label>Delay shown on TV (ms) — 0 after Reset<input id="current" type="number" min="-1000" max="1000" step="1" value="0"></label>
          </div>
          <details><summary>Advanced: known camera timing bias</summary><p class="muted">Only enter a separately measured recording bias; leave at zero if unknown. Uncalibrated phones can introduce systematic error.</p><label>Audio recording bias (ms)<input id="bias" type="number" min="-200" max="200" step="0.1" value="0"></label></details>
        </section>
        <section><h2>Upload your recording</h2>
          <label>Original MOV or MP4 · max 250 MiB<input id="file" type="file" accept=".mov,.mp4,.m4v,video/quicktime,video/mp4"></label>
          <div class="actions"><button id="analyze" class="primary" disabled>Analyze recording</button></div>
          <p id="status" role="status" aria-live="polite"></p>
        </section>
        <section id="result" hidden><h2>Calibration result</h2>
          <div class="metrics">
            <div class="metric"><span>Measured audio timing</span><strong id="late"></strong></div>
            <div class="metric"><span>Suggested delay</span><strong id="target"></strong></div>
            <div class="metric"><span>Estimated resolution</span><strong id="uncertainty"></strong></div>
            <div class="metric"><span>Matched pulses</span><strong id="pulses"></strong></div>
          </div><p id="detail"></p>
          <p class="muted">Recording-device bias is not included unless entered above. An iPhone recording and a 60 Hz TV cannot guarantee perfect sync to a millisecond.</p>
          <div class="actions"><button class="primary" id="publish">Send preview to Fire TV</button><button id="verify">Verify with another recording</button></div>
          <p id="published" role="status"></p>
        </section>
      </main>
      <dialog id="dialog"><h2>Add calibration to a dashboard</h2><p>Appends one full-width A/V Calibration tab without replacing your existing views.</p>
        <label>Dashboard<select id="dashboards"></select></label>
        <p><label style="display:flex;align-items:center"><input id="hideAfter" type="checkbox"> Hide standalone sidebar entry after adding</label></p>
        <p id="placementStatus" role="status"></p>
        <div class="actions"><button id="add" class="primary">Add tab</button><button id="cancel">Cancel</button></div>
      </dialog>`;
    this.$("file").onchange = () => this.selectFile();
    for (const id of ["device","mode","current","bias"]) this.$(id).onchange = () => { this.verifying=null; this.invalidate(); };
    this.$("analyze").onclick = () => this.analyze();
    this.$("publish").onclick = () => this.publish();
    this.$("verify").onclick = () => {
      this.verifying = this.result;
      const target = this.result?.recommended_delay_ms;
      if (target !== undefined) this.$("current").value = String(target);
      this.releaseFile(); this.status("Load the sent preview on PowerPlay, confirm the delay on screen matches this field, then record again BEFORE saving. Back on the TV cancels unsaved changes.");
    };
    this.$("refresh").onclick = () => this.refresh().catch(e => this.status(e.message,true));
    this.$("sidebar").onclick = () => this.setVisibility(!this.hiddenSidebar).catch(e=>this.status(e.message,true));
    this.$("placement").onclick = () => this.openPlacement();
    this.$("add").onclick = () => this.addView();
    this.$("cancel").onclick = () => this.$("dialog").close();
    this.sync();
  }
  status(message, error=false) {
    this.$("status").textContent=message;
    this.$("status").classList.toggle("error", error);
  }
  async api(path="", init={}) {
    const response = await this._hass.fetchWithAuth(API + path, init);
    if (!response.ok) throw new Error((await response.text()).slice(0,500) || "Request failed ("+response.status+")");
    return response.json();
  }
  async refresh() {
    const model = await this.api();
    this.devices=model.devices; this.maxUpload=model.max_upload_bytes;
    const select=this.$("device"), old=select.value;
    select.replaceChildren();
    for (const device of this.devices) {
      const o=document.createElement("option"); o.value=device.entity_id;
      o.textContent=device.name+(device.paired?"":" (not paired)"); select.append(o);
    }
    if (this.devices.some(d=>d.entity_id===old)) select.value=old;
    else this.invalidate();
    this.hiddenSidebar=model.sidebar_hidden; this.sidebarLabel(); this.sync();
    if (!this.devices.length) this.status("Register a Fire TV in PowerLink first.", true);
  }
  sidebarLabel(){this.$("sidebar").textContent=this.hiddenSidebar?"Show standalone entry":"Hide standalone entry";}
  async setVisibility(hidden) {
    const value=await this.api("/sidebar",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({hidden})});
    this.hiddenSidebar=value.sidebar_hidden; this.sidebarLabel();
  }
  invalidate(){this.previewSent=false;this.verificationFailed=false;this.result=null; this.$("result").hidden=true; this.sync();}
  sync() {
    for (const id of ["file","device","mode","current","bias","refresh"])
      this.$(id).disabled=this.busy;
    this.$("analyze").disabled=this.busy || !this.file || !this.$("device").value;
    const paired=this.devices?.some(d=>d.entity_id===this.$("device").value&&d.paired);
    this.$("publish").disabled=this.busy || !this.result || !paired || this.result.within_uncertainty || this.verificationFailed;
    this.$("verify").disabled=this.busy || !this.result || !this.previewSent;
  }
  selectFile(){
    const file=this.$("file").files[0];
    // Reset the previous result while keeping the selected file visible.
    this.releaseFile(false);
    if(!file) return;
    if(file.size>(this.maxUpload||250*1024*1024)){this.$("file").value="";this.status("File exceeds 250 MiB. Use a shorter original recording.",true);return;}
    // The server decodes HEVC/MOV even if Safari or the HA webview cannot.
    this.file=file;this.status(file.name+" — ready for automatic analysis.");this.sync();
  }
  async awaitAnalysis(jobId) {
    const started=Date.now(), deadline=started+10*60*1000;
    let failures=0;
    while(Date.now()<deadline){
      if(this.isConnected===false) throw new Error("Dashboard closed. Analysis will finish on the server.");
      this.status("Recording uploaded. Analyzing locally… "+Math.floor((Date.now()-started)/1000)+"s elapsed. High-frame-rate recordings may take a few minutes.");
      let state;
      try {
        state=await this.api("/jobs/"+encodeURIComponent(jobId));
        failures=0;
      }catch(error){
        if(++failures>=4) throw error;
        await new Promise(resolve=>setTimeout(resolve,2000));
        continue;
      }
      if(state.status==="complete"&&state.result) return state.result;
      if(state.status==="error") throw new Error(state.error||"Recording analysis failed.");
      if(state.status!=="processing") throw new Error("Unexpected analysis status.");
      await new Promise(resolve=>setTimeout(resolve,1500));
    }
    throw new Error("Stopped waiting for analysis after 10 minutes. The server cleans up completed jobs automatically.");
  }
  async analyze(){
    if(this.busy || this.$("analyze").disabled) return;
    if(!this.$("current").reportValidity() || !this.$("bias").reportValidity())return;
    this.invalidate();this.busy=true;this.sync();this.status("Uploading. Automatically locating the screen and matching sound and picture pulses locally…");
    try {
      const params=new URLSearchParams({device:this.$("device").value,mode:this.$("mode").value,
        current:this.$("current").value,bias:this.$("bias").value,deferred:"1"});
      const response=await this.api("?"+params,{method:"POST",body:this.file,headers:{"Content-Type":"application/octet-stream"}});
      this.result=response.job_id?await this.awaitAnalysis(response.job_id):response;
      let r=this.result;
      this.$("late").textContent=r.audio_late_ms>=0?r.audio_late_ms+" ms late":(-r.audio_late_ms)+" ms early";
      this.$("target").textContent=signed(r.recommended_delay_ms);
      this.$("uncertainty").textContent="±"+r.uncertainty_ms+" ms";
      this.$("pulses").textContent=String(r.pulses);
      this.$("detail").textContent=(r.within_uncertainty?"Already within estimated measurement resolution; keep this delay. ":"Preview this correction before saving. ")+
        "Correction: "+signed(r.correction_ms)+" · Recording: "+r.recording_fps+" FPS · pulse variation: "+r.jitter_ms+" ms.";
      if(this.verifying){
        const previous=this.verifying, before=Math.abs(previous.audio_late_ms), after=Math.abs(r.audio_late_ms);
        if(r.within_uncertainty) this.$("detail").textContent += " Verification passed: save the preview on the TV if it still matches the recorded delay.";
        else if(after >= before) { this.verificationFailed=true; this.$("detail").textContent += " Verification did not improve timing. Do not save; use Back on the TV to keep the previous saved setting."; }
        else this.$("detail").textContent += " Verification improved timing but a measurable offset remains. Send the refined preview and verify again.";
        this.verifying=null;
      }
      this.$("published").textContent="";this.$("result").hidden=false;this.status("Analysis complete. The recording was deleted from the server.");
    }catch(e){this.status(e.message,true);}finally{this.busy=false;this.sync();}
  }
  async publish(){
    if(this.busy||!this.result)return;
    this.busy=true;this.sync();
    try {
      await this.api("/publish",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({result_id:this.result.result_id})});
      this.previewSent=true;
      this.$("published").textContent="Preview available for 30 minutes. On the chosen TV, select Load PowerLink calibration, then record again to verify before saving. Back cancels and preserves the prior setting.";
    }catch(e){this.$("published").textContent=e.message;}finally{this.busy=false;this.sync();}
  }
  async openPlacement(){
    this.$("dialog").showModal();this.$("dashboards").replaceChildren();this.$("hideAfter").checked=false;this.$("add").disabled=true;
    this.$("placementStatus").textContent="Loading dashboards…";
    try{
      const list=await this._hass.callWS({type:"lovelace/dashboards/list"});
      for(const d of list.filter(d=>d.mode==="storage"&&d.url_path)){
        const o=document.createElement("option");o.value=d.url_path;o.textContent=d.title||d.url_path;this.$("dashboards").append(o);
      }
      this.$("add").disabled=!this.$("dashboards").options.length;
      this.$("placementStatus").textContent=this.$("add").disabled?"No editable storage dashboards found. You can manually add custom:powerlink-calibration-card.":"";
    }catch(e){this.$("placementStatus").textContent=e.message;}
  }
  async addView(){
    const url=this.$("dashboards").value;
    if(!url)return;
    this.$("add").disabled=true;this.$("cancel").disabled=true;
    try{
      const latest=await this._hass.callWS({type:"lovelace/config",url_path:url,force:true});
      const result=appendCalibrationView(latest);
      if(result.added)await this._hass.callWS({type:"lovelace/config/save",url_path:url,config:result.config});
      // Hide only after confirming the dashboard write succeeded.
      let message=result.added?"Calibration tab added.":"Calibration tab already exists.";
      if(this.$("hideAfter").checked){
        try{await this.setVisibility(true);message+=" Standalone entry hidden.";}catch(e){message+=" Tab added, but hiding failed: "+e.message;}
      }
      this.$("dialog").close();this.status(message+" Open /"+url+"/"+VIEW);
    }catch(e){this.$("placementStatus").textContent=e.message;}
    finally{this.$("add").disabled=false;this.$("cancel").disabled=false;}
  }
}
if(!customElements.get("powerlink-calibration-panel"))customElements.define("powerlink-calibration-panel",PowerLinkCalibration);
class PowerLinkCalibrationCard extends HTMLElement{
  setConfig(config){if(!config)throw new Error("Invalid PowerLink calibration configuration");this.render();}
  set hass(value){this._hass=value;this.render();this.panel.hass=value;}
  connectedCallback(){this.render();}
  render(){if(!this.panel){this.panel=document.createElement("powerlink-calibration-panel");this.panel.setAttribute("embedded","");this.append(this.panel);}if(this._hass)this.panel.hass=this._hass;}
  getCardSize(){return 12;}
  static getStubConfig(){return {type:CARD};}
}
if(!customElements.get("powerlink-calibration-card"))customElements.define("powerlink-calibration-card",PowerLinkCalibrationCard);
window.customCards=window.customCards||[];
if(!window.customCards.some(c=>c.type==="powerlink-calibration-card"))window.customCards.push({type:"powerlink-calibration-card",name:"PowerLink Calibration",description:"Automatically measure PowerPlay A/V sync from an original recording.",preview:false});

