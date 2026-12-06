"""Document current method-isolation blockers without launching false baselines."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from experiments.po_reuse.evaluate import write


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args()
    environment=dict(os.environ,PO_TRACE_ENABLED='0',PO_GENERATION_ENABLED='0',PO_REUSE_ENABLED='0',PO_RUNTIME_POLICY='context')
    probe=subprocess.run([sys.executable,'-c','from core.po_runtime import create_runtime; assert create_runtime(object()) is None; print("disabled runtime is None")'],env=environment,capture_output=True,text=True,check=True)
    paths=['strategies/form_tasks.py','core/po_runtime.py','core/page_objects.py','experiments/application_exploration/worker.py','experiments/po_reuse/worker.py']
    evidence={}
    for name in paths:
        lines=Path(name).read_text().splitlines()
        evidence[name]=dict(sha256=hashlib.sha256(Path(name).read_bytes()).hexdigest(),lines=[dict(line=i+1,text=line.strip()) for i,line in enumerate(lines) if any(key in line for key in ['po=driver.page_objects','form=po.form',"not probe(driver.page)['open']",'if not config.active',"instrument('C'","group == 'A'"])])
    consumers=[]
    for directory in ('core','strategies','infrastructure'):
        for path in Path(directory).rglob('*.py'):
            if 'COMPONENT_MEMORY_ENABLED' in path.read_text():consumers.append(str(path))
    if 'COMPONENT_MEMORY_ENABLED' in Path('main.py').read_text():consumers.append('main.py')
    write(a.root/'method-preflight.json',dict(confirmatory_ready=False,disabled_runtime_probe=probe.stdout.strip(),memory_flag_production_consumers=consumers,evidence=evidence,
        note='This rejects the available task adapter, not the possibility of evaluating these methods after experiment-only adapter work. Core algorithms remain frozen.'))

if __name__=='__main__':main()
