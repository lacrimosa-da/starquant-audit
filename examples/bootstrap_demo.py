"""Synthetic aligned returns; demonstrate mechanics, not actual evidence."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from starquant_audit import paired_block_bootstrap
import json

base=[.001,-.002,.003,0,.004,-.003,.001,-.001,.002,-.004,
      .001,.003,-.002,.001,.002,-.002,.004,-.001,0,-.003]
test=[.002,-.001,.002,.001,.002,-.002,0,.001,.001,-.003,
      .001,.002,-.001,.002,.001,-.001,.003,-.002,.001,-.002]
print(json.dumps([paired_block_bootstrap(base,test,block=b) for b in (1,3,5)],indent=2))
