"""Small expression adapter and opt-in native runners for Node and the JDK."""
import ast
import json
import re
import subprocess
import tempfile
from pathlib import Path

EXTENSIONS = {".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".java"}
JS = r"(?:\bfunction\s+(\w+)|\b(?:const|let|var)\s+(\w+)\s*=)\s*\(([^()]*)\)\s*(?::\s*[\w\[\]]+\s*)?(?:=>\s*)?"
JAVA = r"\bstatic\s+(?:final\s+)?[\w\[\]]+\s+(\w+)\s*\(([^()]*)\)\s*"
NODE = r"""
const fs = require('node:fs');
const {pathToFileURL} = require('node:url');
(async () => {
 const mod = await import(pathToFileURL(process.argv[2]).href);
 const rows = JSON.parse(fs.readFileSync(0, 'utf8'));
 const values = [];
 for (const [name,args] of rows) {
   const fn = mod[name] ?? mod.default?.[name] ?? mod.default;
   if(typeof fn !== 'function') throw Error('Missing export '+name);
   try {
     const value = await fn(...args);
     if (JSON.stringify(value)===undefined || (typeof value==='number' && !Number.isFinite(value)))
       throw Error('Non-JSON return value');
     values.push({value});
   } catch(e) { values.push({error:String(e)}); }
 }
 fs.writeFileSync(process.argv[3],JSON.stringify(values));
})().catch(e=>{console.error(e);process.exitCode=1});
"""


def functions(path, source):
    java = path.suffix == ".java"
    for m in re.finditer(JAVA if java else JS,source):
        name = m[1] if java else m[1] or m[2]
        raw = m[2] if java else m[3]
        params = [x.strip().split()[-1] if java else x.split(":")[0].strip()
                  for x in raw.split(",") if x.strip()]
        if not all(x.isidentifier() for x in params):
            continue
        at = m.end()
        body = source[at:]
        pattern = r"\{\s*return\s+([^;\n{}]+?)\s*;?\s*\}" if body.startswith("{") else r"([^;\n{}]+)"
        match = re.match(pattern,body)
        line = source.count("\n",0,at)+1
        expr = "unsupported()"
        if match:
            line = source.count("\n",0,at+match.start(1))+1
            val = match[1].strip()
            if (re.fullmatch(r"[\w\s().+*<>=-]+", val) and "**" not in val
                    and ">>" not in val and "<<" not in val):
                try:
                    node = ast.parse(val,mode="eval")
                    allowed = (ast.Expression,ast.Constant,ast.Name,ast.Load,ast.Compare,ast.BinOp,
                               ast.UnaryOp,ast.USub,ast.UAdd,ast.Gt,ast.Lt,ast.GtE,ast.LtE,
                               ast.Add,ast.Sub,ast.Mult)
                    if all(isinstance(x,allowed) and not (isinstance(x,ast.Compare) and len(x.ops)>1)
                           for x in ast.walk(node)):
                        expr = val
                except SyntaxError:
                    pass
        try:
            fn = ast.parse(f"def {name}({','.join(params)}):\n    return {expr}").body[0]
        except SyntaxError:
            continue
        ast.increment_lineno(fn,line-2)
        fn.lineno = max(1,fn.lineno)
        yield fn


def run_cmd(cmd, tmp, data=None):
    result = subprocess.run(cmd,cwd=tmp,input=data,capture_output=True,text=True,
                            encoding="utf-8",errors="replace",timeout=30)
    if result.returncode:
        raise ValueError((result.stderr or result.stdout or "Native runner failed")[-1500:])


def java_values(path,rows,tmp,output):
    source = path.read_text(encoding="utf-8-sig")
    if re.search(r"^\s*package\s",source,re.M) or not path.stem.isidentifier():
        raise ValueError("Use a standalone Java class without a package")
    code = ["class BrtHarness { public static void main(String[] a) throws Exception {",
            "try (var out = new java.io.PrintWriter(a[0])) {"]
    for name,args,_ in rows:
        if not all(type(x) in (int,float,bool) for x in args):
            raise ValueError("Java examples require numeric or boolean inputs")
        inputs = ",".join(json.dumps(x,allow_nan=False) for x in args)
        code.append("try { Object v = "+path.stem+"."+name+"("+inputs+");"
                    'if (!(v instanceof Number || v instanceof Boolean)) throw new Exception();'
                    'out.println(v); } catch(Exception e) {out.println("ERROR");}')
    code.append("}}}")
    (tmp/"BrtHarness.java").write_text("\n".join(code),encoding="utf-8")
    run_cmd(["javac","-proc:none","-d",str(tmp),str(path),"BrtHarness.java"],tmp)
    run_cmd(["java","-cp",str(tmp),"BrtHarness",str(output)],tmp)
    return [{"error":"Java exception or unsupported result"} if s=="ERROR" else {"value":json.loads(s)}
            for s in output.read_text().splitlines()]


def native(path,rows):
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        output = tmp/"results.json"
        if path.suffix==".java":
            values = java_values(path,rows,tmp,output)
        else:
            (tmp/"worker.cjs").write_text(NODE,encoding="utf-8")
            run_cmd(["node","worker.cjs",str(path),str(output)],tmp,json.dumps(rows))
            values = json.loads(output.read_text(encoding="utf-8"))
    results = []
    for (name,args,want),v in zip(rows,values,strict=True):
        actual = v.get("error",v.get("value"))
        ok = "error" not in v and actual==want and isinstance(actual,bool)==isinstance(want,bool)
        results.append(dict(name=name,args=args,expected=want,actual=actual,lines=[],
                            status="pass" if ok else "fail"))
    return results


def repair(path,source,fn,rows,results,check):
    if any(r["status"]=="blocked" for r in results):
        return
    lines = source.splitlines(keepends=True)
    i = fn.body[0].lineno
    old = lines[i-1]
    for m in re.finditer(r">=|<=|(?<![=])[<>]|[+*-]",old):
        alt = {">":">=","<":"<=",">=":">","<=":"<","+":"*","*":"+","-":"+"}[m.group()]
        new = old[:m.start()]+alt+old[m.end():]
        changed = lines[:]
        changed[i-1] = new
        items = [f for f in functions(path,"".join(changed)) if f.name==fn.name]
        if len(items)==1 and all(r["status"]=="pass" for r in check(items[0],rows)):
            return dict(line=i,before=old.rstrip("\r\n"),after=new.rstrip("\r\n"),verified=len(rows))
