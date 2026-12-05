"""Systematic route-entry assessment using the same autonomous production agent."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--steps',type=int,default=14);a=p.parse_args()
 seed=json.loads((a.output/'seed.json').read_text())
 routes=[('root','/'),('project','/projects/'+seed['projects'][0]),('board','/boards/'+seed['boards'][0]),('card','/cards/'+seed['cards'][0]),('settings','/settings')]+[(s,'/settings/'+s) for s in ('profile','preferences','account','authentication','about','instance','users')]+[('project-settings','/projects/'+seed['projects'][0]+'/settings'),('login','/login'),('register','/register'),('not-found','/__assessment_missing__')]
 for name,path in routes:
  out=a.output/('route-'+name)
  if (out/'phase.json').exists():continue
  command=[sys.executable,'-m','experiments.application_exploration.run','--output',str(a.output),'--phase','route-'+name,'--path',path,'--minutes','1','--steps',str(a.steps),'--po']
  if name in ('login','register','not-found'):command+=['--anonymous']
  result=subprocess.run(command)
  if result.returncode:raise SystemExit(result.returncode)
if __name__=='__main__':main()
