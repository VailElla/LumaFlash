// Query the same registry that supplies the advanced client. No network, USB or image required.
import {execFileSync} from "node:child_process";
import {existsSync} from "node:fs";
import {fileURLToPath} from "node:url";
import path from "node:path";

const root = fileURLToPath(new URL("../../",import.meta.url));
const local = path.join(root,".venv",process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const python = process.env.PYTHON || (existsSync(local) ? local : process.platform === "win32" ? "python" : "python3");

export function registry() {
  const script = `
import sys,json
sys.path[:0] = ["studio","keypatch"]
import server
keys = ("id","model","identity","options","power","option_states","feature_summary","capabilities")
print(json.dumps([{k:d.get(k) for k in keys} for d in server._device_rows()],ensure_ascii=False))
`;
  return JSON.parse(execFileSync(python,["-c",script],{cwd:root,encoding:"utf8",maxBuffer:32*1024*1024}));
}
