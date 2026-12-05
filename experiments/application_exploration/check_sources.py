"""Verify the application assessment never changed production implementation bytes."""
import hashlib
import json
from pathlib import Path
import sys
root=Path(sys.argv[1]);fixture=json.loads((root/'fixture.json').read_text())
result={p:hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in fixture['source_hashes'].items()}
(root/'source-integrity.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
raise SystemExit(0 if all(result.values()) else 1)
