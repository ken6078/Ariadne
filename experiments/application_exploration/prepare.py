"""Create a separate disposable fixture; never adopt existing Docker resources."""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from experiments.po_reuse.evaluate import Environment,write,request

FILES=['main.py','core/component_memory.py','core/page_objects.py','core/dropdown_objects.py','core/date_picker_objects.py','core/po_runtime.py','infrastructure/browser_drivers.py','strategies/exploration.py']
def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--port',type=int,default=3310);p.add_argument('--prefix',default='fullapp-assessment-20261205');p.add_argument('--restore-fixture',type=Path);a=p.parse_args()
 out=a.output.resolve();out.mkdir(parents=True,exist_ok=True)
 if (out/'fixture.json').exists():raise SystemExit('Fixture already exists; use a fresh output directory')
 env=Environment(shutil.which('docker'),a.port,a.prefix)
 try:
  env.setup()
  if a.restore_fixture:
   env.reset(gzip.decompress((a.restore_fixture/'initial-database.sql.gz').read_bytes()))
   seed=json.loads((a.restore_fixture/'seed.json').read_text())
  else:seed=env.seed()
  projects=request(env.base+'/api/projects',token=request(env.base+'/api/access-tokens',{'emailOrUsername':'po-evaluation@selab.test','password':'Evaluation!234'})['item'])
  seed['projects']=[v['id'] for v in projects['items']]
  dump=env.cmd('exec','-e','PGPASSWORD=notpassword',env.db,'pg_dump','-U','postgres','-d','4gaBoards','--clean','--if-exists','--no-owner','--no-privileges')
  with gzip.open(out/'initial-database.sql.gz','wb') as f:f.write(dump)
  write(out/'seed.json',seed)
  write(out/'fixture.json',dict(base=env.base,coverage=env.coverage,prefix=a.prefix,port=a.port,created=env.created,docker=env.docker,created_at=datetime.now(timezone.utc).isoformat(),image=env.cmd('image','inspect','agentoccam/4gaboards:3.1.9-coverage','--format','{{.Id}}').decode().strip(),git_head=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),source_hashes={f:hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in FILES},database_sha256=hashlib.sha256(dump).hexdigest()))
  source=out/'source';source.mkdir(exist_ok=True)
  for container_path,destination in [('/app/client/src','client'),('/app/server/config/routes.js','server-routes.js'),('/app/server/api/models','models')]:
   if not (source/destination).exists():env.cmd('cp',env.app+':'+container_path,str(source/destination))
  (out/'starting-worktree.patch').write_bytes(subprocess.check_output(['git','diff','--binary']))
  print('Prepared',env.base,flush=True)
 except Exception:
  env.close();raise
if __name__=='__main__':main()
