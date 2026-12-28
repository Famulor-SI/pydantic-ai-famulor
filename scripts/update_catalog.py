import hashlib
import json
import sys
from pathlib import Path

import httpx

repo = Path(__file__).resolve().parents[1]
pkg = repo / "src/pydantic_ai_famulor"
pkg.mkdir(parents=True, exist_ok=True)
if len(sys.argv) > 1:
    raw = Path(sys.argv[1]).read_bytes()
else:
    with httpx.Client(timeout=60, follow_redirects=False) as client:
        response = client.get("https://docs.famulor.io/api-reference/openapi.json")
        response.raise_for_status()
        raw = response.content
d = json.loads(raw)


def lookup(ref):
    y = d
    for k in ref[2:].split("/"):
        y = y[k.replace("~1", "/").replace("~0", "~")]
    return y


schemas = {}


def clean(x):
    if isinstance(x, list):
        return [clean(v) for v in x]
    if not isinstance(x, dict):
        return x
    if "$ref" in x:
        ref = x["$ref"]
        name = ref.split("/")[-1]
        if ref.startswith("#/components/schemas/"):
            if name not in schemas:
                schemas[name] = {}
                schemas[name] = clean(lookup(ref))
            return {"$ref": "#/$defs/" + name}
        return clean(lookup(ref))
    out = {}
    for k, v in x.items():
        if k in ("example", "examples", "externalDocs", "xml"):
            continue
        if k in ("properties", "patternProperties"):
            out[k] = {a: clean(b) for a, b in v.items()}
        else:
            out[k] = clean(v)
    if isinstance(out.get("description"), str) and len(out["description"]) > 240:
        out["description"] = out["description"][:237] + "..."
    return out


ops = {}
for p, item in d["paths"].items():
    for m, o in item.items():
        if m not in ("get", "post", "put", "patch", "delete"):
            continue
        merged = {}
        for q in item.get("parameters", []) + o.get("parameters", []):
            if "$ref" in q:
                q = lookup(q["$ref"])
            merged[(q["in"], q["name"])] = q
        params = []
        for q in merged.values():
            e = {
                "name": q["name"],
                "in": q["in"],
                "required": bool(q.get("required")),
                "schema": clean(q.get("schema", {})),
            }
            if q.get("description"):
                e["description"] = q["description"][:240]
            if "explode" in q:
                e["explode"] = q["explode"]
            params.append(e)
        op = {
            "method": m.upper(),
            "path": p,
            "summary": o.get("summary", ""),
            "tags": o.get("tags", []),
            "parameters": params,
        }
        rb = o.get("requestBody")
        if rb:
            if "$ref" in rb:
                rb = lookup(rb["$ref"])
            ct = next(iter(rb.get("content", {})))
            op["body"] = {
                "required": bool(rb.get("required")),
                "content_type": ct,
                "schema": clean(rb["content"][ct].get("schema", {})),
            }
        ops[o["operationId"]] = op

# Hide webhook signing secret from model-facing schema.
w = ops["createWebhookSubscription"]["body"]
ws = w["schema"]
if "$ref" in ws:
    name = ws["$ref"].split("/")[-1]
    ws = json.loads(json.dumps(schemas[name]))
    ws["properties"].pop("secret", None)
    ws["required"] = [r for r in ws.get("required", []) if r != "secret"]
    w["schema"] = ws
else:
    ws["properties"].pop("secret", None)
    ws["required"] = [r for r in ws.get("required", []) if r != "secret"]

cat = {
    "source": "https://docs.famulor.io/api-reference/openapi.json",
    "sha256": hashlib.sha256(raw).hexdigest(),
    "operations": ops,
    "$defs": schemas,
}
(pkg / "catalog.json").write_text(json.dumps(cat, ensure_ascii=False, separators=(",", ":")) + "\n")
print(len(ops), len(schemas), (pkg / "catalog.json").stat().st_size)
