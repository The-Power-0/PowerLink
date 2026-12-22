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


if __name__ == "__main__":
    unittest.main()
