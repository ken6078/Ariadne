"""Remove only the three disposable resources recorded by this assessment."""
import argparse
import json
from pathlib import Path
from experiments.po_reuse.evaluate import Environment

def main():
 p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();fixture=json.loads((a.root/'fixture.json').read_text())
 env=Environment(fixture['docker'],fixture['port'],fixture['prefix'])
 expected={('network',env.network),('container',env.db),('container',env.app)}
 assert {tuple(v) for v in fixture['created']}==expected
 env.created=[tuple(v) for v in fixture['created']];env.close()
 (a.root/'cleanup.json').write_text(json.dumps(dict(resources=fixture['created'],requested=True),indent=2)+'\n')
if __name__=='__main__':main()
