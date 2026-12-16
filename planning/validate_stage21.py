#!/usr/bin/env python3
"""Stage 2.1 evidence checks; never changes production files."""
import ast,csv,hashlib,json,pathlib,re,subprocess,sys,zipfile
from collections import Counter
P=pathlib.Path
OUT=P("stage21-report");OUT.mkdir(exist_ok=True)
def read(name):return json.loads((P("planning")/name).read_text())
def save(name,data):(OUT/name).write_text(json.dumps(data,indent=2)+"\n")
def inventory():
    rows=list(csv.DictReader(open("planning/file_inventory.csv")))
    result=[]
    for row in rows:
        p=P(row["source_path"])
        if row["disposition"]!="dependency_candidate":continue
        if row["source_path"]=="scripts/realworld_v2_catalog.R":
            retired=P(row["source_path"]).read_text()
            if not re.search(r"(?m)^stop\('Retired catalog entrypoint:",retired):raise ValueError("Retirement guard changed")
            continue
        if not p.is_file():
            result.append({"path":str(p),"status":"missing"});continue
        b=p.read_bytes()
        sha=hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()
        refs=[]
        if p.suffix==".py":
            try:ast.parse(b,filename=str(p));syntax="pass"
            except SyntaxError as e:syntax=str(e)
        else:syntax="not_python"
        if p.suffix==".R":
            refs=sorted(set(re.findall(r"""['"]((?:R|scripts)/[^'"\n]+\.R)['"]""",b.decode(errors="replace"))))
        result.append({"path":str(p),"status":"present","hash_match":sha==row["git_blob_sha"],"python_syntax":syntax,"r_literal_refs":refs,"missing_literal_refs":[r for r in refs if not P(r).is_file()]})
    save("dependencies.json",result)
    return result
def archive():
    rows=list(csv.DictReader(open("planning/archive_index.csv")))
    selected=[r["manifest_path"] for r in rows if re.search(r"actions-.*(?:pairwise-global-(?:heldout|stress)|stress-v2-.*global)",r["manifest_path"])]
    receipts=[]
    for path in selected:
        p=P(path);m=json.loads(p.read_text());zpath=OUT/"temporary.zip"
        rec={"manifest":path,"sha256":m["sha256"],"members":[]}
        try:
            subprocess.run(["git","lfs","pull","--include",str(p.parent)+"/**","--exclude",""],check=True)
            subprocess.run([sys.executable,"scripts/archive/restore_archive.py",str(p.parent),"--output",str(zpath)],check=True)
            with zipfile.ZipFile(zpath) as z:
                for item in z.infolist():
                    if item.is_dir():continue
                    rec["members"].append({"name":item.filename,"bytes":item.file_size,"crc32":item.CRC})
                    if item.filename.lower().endswith((".csv",".json",".tsv")) and item.file_size<=20_000_000 and re.search(r"summary|taxonomy|aggregate|scope|tier|leader|manifest|comparison|matrix",item.filename,re.I):
                        dest=OUT/"recovered"/p.parent.name/item.filename
                        if not dest.resolve().is_relative_to(OUT.resolve()):raise ValueError("unsafe member")
                        dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(z.read(item))
            rec["status"]="verified"
        except Exception as e:rec.update(status="failed",error=str(e))
        finally:
            zpath.unlink(missing_ok=True)
            for part in m["parts"]:
                local=p.parent/part["name"]
                if local.exists() and local.stat().st_size>1024:
                    local.unlink()
        receipts.append(rec)
        save("archive_recovery.json",receipts)
    return receipts
def closure():
    first=read("table_numeric_reconciliation_pass1.json");second=read("table_numeric_reconciliation_pass2.json")
    tables=first+second
    objects=list(csv.DictReader(open("planning/current_manuscript_object_map.csv")))
    full={t["label"] for t in tables if all(c["match"] for c in t["checks"])}
    figures={r["label"] for r in objects if r["status"]=="EXACT_BLOB_MATCH"}
    generators=read("canonical_figure_generator_map.json")
    stems={s for g in generators for s in g["outputs"]}
    traced=figures|{r["label"] for r in objects if P(r["canonical_asset"]).stem in stems}
    deps=json.loads((OUT/"dependencies.json").read_text()) if (OUT/"dependencies.json").exists() else []
    archives=json.loads((OUT/"archive_recovery.json").read_text()) if (OUT/"archive_recovery.json").exists() else []
    runtime=(OUT/"runtime.exit").read_text().strip()=="0" if (OUT/"runtime.exit").exists() else False
    unresolved=[r["label"] for r in objects if r["label"].startswith("tab:") and r["label"].removeprefix("tab:") not in full]
    unresolved_figures=[r["label"] for r in objects if r["label"].startswith("fig:") and r["label"] not in figures]
    report={"tables_fully_reconciled":len(full),"tables_unresolved":unresolved,"figures_exact":len(figures),"figures_traced":len(traced),"figures_not_binary_verified":unresolved_figures,"runtime_smokes_pass":runtime,"dependency_candidates":len(deps),"dependency_failures":[d for d in deps if d["status"]!="present" or not d.get("hash_match") or d.get("missing_literal_refs") or d.get("python_syntax") not in ("pass","not_python")],"archives_verified":sum(a["status"]=="verified" for a in archives),"archives_failed":[a["manifest"] for a in archives if a["status"]!="verified"],"selection_approved":False,"limitations":["Private manuscript sources not available to public Actions token; prior numerical reports are reused, not independent full reconciliation.","Recovered archive members are evidence candidates, not automatically reconciled manuscript cells.","Generator provenance is not bitwise image regeneration.","No final selection approved."]}
    report["closed"]=not (report["tables_unresolved"] or report["figures_not_binary_verified"] or not report["runtime_smokes_pass"] or report["dependency_failures"] or report["archives_failed"] or not report["selection_approved"])
    save("closure.json",report)
    print(json.dumps(report,indent=2))
    return 0 if report["closed"] else 1
if __name__=="__main__":
    if sys.argv[1]=="dependencies":inventory()
    elif sys.argv[1]=="archives":archive()
    elif sys.argv[1]=="closure":sys.exit(closure())
