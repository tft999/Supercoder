"""Checks incremental preservation, Markdown-only skills and no-op behavior."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import skill_revision as s
import hashlib
old="## 步骤\n保留金额条件。\n## 反例\n不能误删其他标题。"
package=old
patch=dict(previous_digest='sha256:'+hashlib.sha256(package.encode()).hexdigest(),
           diagnosis=[dict(observation='空标题',counterexample='其他标题不可删')],
           edits=[dict(action='insert_after',anchor='保留金额条件。',text='删除专属空标题。')])
new=s.revise(package,patch)
assert '不能误删其他标题。' in new
for data in [dict(body=old),dict(),dict(files={'../oops.py':'pass'})]:
    try:s.revise(package,data)
    except ValueError:pass
    else:raise AssertionError(data)
try:s.revise(old,dict(body=old+'\n---'))
except ValueError:pass
else:raise AssertionError()
print("PASS incremental preservation, Markdown-only submission and no-op")
