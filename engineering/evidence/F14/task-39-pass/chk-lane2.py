import json, pathlib, re, sys, subprocess, time
S="/private/tmp/claude-501/-Users-mikehiggins-Desktop-repos-open-proof-network/912d7573-d977-4831-b95d-a2eb1618fbbf/scratchpad"
rid=sys.argv[1]
wf=pathlib.Path(sys.argv[2]) if len(sys.argv)>2 else None
import os
d=pathlib.Path(os.environ.get("RDIR") or f"{S}/wref2/refused/{rid}")
strip=lambda t: re.sub(r"(?m)^import .*\n","",t)
indent=lambda t: re.sub(r"(?m)^(theorem|lemma)(\s)", r" \1\2", t)
def closeup(t):
    st=[]
    for l in t.split("\n"):
        m=re.match(r"^(namespace|section|noncomputable section)\b\s*(\S*)",l)
        if m: st.append(m.group(2) if m.group(1)=="namespace" else (m.group(2) or None)); continue
        m=re.match(r"^end\b\s*(\S*)\s*$",l)
        if m and st: st.pop()
    return t+"".join(f"\nend {x}" if x else "\nend" for x in reversed(st))
def topo(d):
    fs={p.stem:p for p in (d/'defs').glob('*.lean')}
    out=[];seen=set()
    def visit(s):
        if s in seen or s not in fs: return
        seen.add(s)
        for m in re.findall(r"(?m)^import Defs\.(\S+)",fs[s].read_text()): visit(m)
        out.append(fs[s])
    for s in sorted(fs): visit(s)
    return out
defs="".join(f"\nsection\n{closeup(indent(strip(p.read_text())))}\nend\n" for p in topo(d))
statement="import Mathlib\n"+defs+"\n"+strip((d/'Statement.lean').read_text())
w=wf.read_text() if wf else "theorem witness : True := trivial"
body={"mode":"witness","target_id":"goldbach","statement":statement,"content":w}
req=pathlib.Path(f"{S}/wpass/l2work/req-{rid}.json"); req.write_text(json.dumps(body))
tok=pathlib.Path(f"{S}/wpass/shared.token").read_text().strip()
for attempt in range(3):
    p=subprocess.run(["curl","-sS","-m","90","-X","POST","https://api.openproofnetwork.org/check","-H",f"Authorization: Bearer {tok}","-H","Content-Type: application/json","--data",f"@{req}","-D",f"{S}/wpass/l2work/hdr.txt"],capture_output=True,text=True)
    out=p.stdout
    if not out.strip():
        print("no answer, retry"); time.sleep(5); continue
    pathlib.Path(f"{S}/wpass/l2work/resp-{rid}.json").write_text(out)
    try: j=json.loads(out)
    except Exception: print("RAW",out[:500],p.stderr[:300]); j={}
    code=j.get("code") or (j.get("error") or {}).get("code") if isinstance(j.get("error"),dict) else j.get("code")
    if "timeout" in out and attempt==0: print("timeout, retry"); continue
    if "429" in open(f"{S}/wpass/l2work/hdr.txt").read().split("\n")[0]:
        ra=[l for l in open(f"{S}/wpass/l2work/hdr.txt") if l.lower().startswith("retry-after")]
        t=int(ra[0].split(":")[1]) if ra else 60; print("429 wait",t); time.sleep(t); continue
    break
wt=j.get("witness") or {}
print("okay:",j.get("okay"),"matches:",wt.get("matches"))
print("expected:",wt.get("expected"))
if not j.get("okay") or not wt.get("matches"):
    print(json.dumps({k:v for k,v in j.items() if k not in("witness",)},indent=1)[:2500])
    print("witness:",json.dumps(wt)[:800])
