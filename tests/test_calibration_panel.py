"""Check dashboard placement without loading Home Assistant or modifying a live dashboard."""
import shutil
import subprocess
from pathlib import Path
import unittest

PANEL = Path(__file__).resolve().parents[1] / "custom_components" / "powerlink" / "calibration_panel.js"


@unittest.skipUnless(shutil.which("node"), "Node.js not installed")
class DashboardPlacementTests(unittest.TestCase):
    def test_view_append_is_idempotent_and_preserves_existing_config(self):
        subprocess.run(["node", "-e", r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const context=vm.createContext({HTMLElement:class {},customElements:{get(){},define(){}},window:{}});
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),context);
const add=context.appendCalibrationView;
const config={title:'TV Control Beta',views:[{path:'app-updates',cards:[{type:'markdown'}]}],other:{a:1}};
const original=JSON.stringify(config);
const one=add(config);
assert(one.added);
assert.equal(one.config.views.length,2);
assert.equal(JSON.stringify(config),original);
assert.equal(JSON.stringify(one.config.views[0]),JSON.stringify(config.views[0]));
assert.equal(one.config.views[1].cards[0].type,'custom:powerlink-calibration-card');
assert.equal(add(one.config).added,false);
assert.throws(()=>add({views:[{path:'powerlink-calibration',type:'sections'}]}));
assert.throws(()=>add({strategy:{type:'original'},views:[]}));
""", str(PANEL)], check=True)


@unittest.skipUnless(shutil.which("node"), "Node.js not installed")
class AutomaticUploadTests(unittest.TestCase):
    def test_analyze_without_preview_or_ruler(self):
        subprocess.run(["node","-e",r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const context=vm.createContext({HTMLElement:class {},customElements:{get(){},define(){}},window:{},URLSearchParams});
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+'\nthis.Panel=PowerLinkCalibration;',context);
const panel=Object.create(context.Panel.prototype), elements={};
for(const id of ['device','mode','current','bias','file','refresh','analyze','publish','verify','result','late','target','uncertainty','pulses','detail','published','status']) elements[id]={value:'',reportValidity(){return true},classList:{toggle(){}}};
elements.device.value='living'; elements.mode.value='pcm';elements.current.value='0';elements.bias.value='0';
panel.$=id=>elements[id];panel.busy=false;panel.file={name:'capture.mov'};panel.devices=[{entity_id:'living',paired:true}];
panel.api=async(path,init)=>{
 assert(!path.includes('zero_x')&&!path.includes('edge_x'));
 assert(path.includes('device=living'));assert(path.includes('deferred=1'));assert.equal(init.body.name,'capture.mov');
 return {audio_late_ms:100,recommended_delay_ms:-100,uncertainty_ms:22,pulses:7,correction_ms:-100,recording_fps:60,jitter_ms:5,within_uncertainty:false,result_id:'id'};
};
panel.analyze().then(()=>{assert.equal(panel.result.result_id,'id');assert(!elements.result.hidden);assert(!elements.publish.disabled);}).catch(e=>{console.error(e);process.exitCode=1});
""",str(PANEL)],check=True)

    def test_deferred_analysis_polls_to_completion(self):
        subprocess.run(["node","-e",r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const context=vm.createContext({HTMLElement:class {},customElements:{get(){},define(){}},window:{},URLSearchParams,setTimeout:fn=>fn()});
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+'\nthis.Panel=PowerLinkCalibration;',context);
const panel=Object.create(context.Panel.prototype), elements={};
for(const id of ['device','mode','current','bias','file','refresh','analyze','publish','verify','result','late','target','uncertainty','pulses','detail','published','status']) elements[id]={value:'',reportValidity(){return true},classList:{toggle(){}}};
elements.device.value='living'; elements.mode.value='pcm';elements.current.value='0';elements.bias.value='0';
panel.$=id=>elements[id];panel.busy=false;panel.file={name:'capture.mov'};panel.devices=[{entity_id:'living',paired:true}];
let polls=0;
panel.api=async(path,init)=>{
 if(init?.method==='POST'){assert(path.includes('deferred=1'));return {job_id:'job',status:'processing'};}
 assert.equal(path,'/jobs/job');
 if(polls++===0)return {status:'processing'};
 return {status:'complete',result:{audio_late_ms:100,recommended_delay_ms:-100,uncertainty_ms:22,pulses:7,correction_ms:-100,recording_fps:240,jitter_ms:5,within_uncertainty:false,result_id:'id'}};
};
panel.analyze().then(()=>{assert.equal(polls,2);assert.equal(panel.result.result_id,'id');assert(!elements.result.hidden);assert(!elements.publish.disabled);}).catch(e=>{console.error(e);process.exitCode=1});
""",str(PANEL)],check=True)


if __name__ == "__main__":
    unittest.main()
