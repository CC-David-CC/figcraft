"""Keep FigCraft's Trunk site within the release host's per-file limit."""

import base64
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys


def digest(path, algorithm):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algorithm)


def replace_once(text, pattern, replacement):
    updated, count = re.subn(pattern, lambda match: replacement, text)
    if count != 1:
        raise SystemExit("Could not identify the expected Trunk WebAssembly bootstrap.")
    return updated


def fit(site, limit):
    modules = list(site.glob("*.wasm"))
    if len(modules) != 1:
        raise SystemExit("Expected one FigCraft WebAssembly module from Trunk.")
    [module] = modules
    original_size = module.stat().st_size
    if original_size <= limit:
        print(f"{module.name}: {original_size} bytes")
        return

    if not re.fullmatch(r"[a-z0-9_-]+\.wasm", module.name):
        raise SystemExit("Unexpected FigCraft WebAssembly asset name.")
    original_hash = digest(module, "sha256").hexdigest()
    asset = module.with_name(module.name + ".bin")
    with module.open("rb") as source, asset.open("xb") as destination:
        with gzip.GzipFile(filename="", fileobj=destination, mode="wb", mtime=0) as encoded:
            shutil.copyfileobj(source, encoded)
    stored_size = asset.stat().st_size
    if stored_size > limit:
        raise SystemExit(f"{asset.name}: {stored_size} bytes, over the {limit}-byte release limit.")
    with gzip.open(asset, "rb") as decoded:
        if hashlib.file_digest(decoded, "sha256").hexdigest() != original_hash:
            raise SystemExit("Compressed FigCraft WebAssembly differs from the compiled module.")

    # Trunk has already generated the bindings and integrity for its JavaScript assets. Preserve
    # those parts of the bootstrap and give wasm-bindgen an ordinary application/wasm stream.
    integrity = "sha384-" + base64.b64encode(digest(asset, "sha384").digest()).decode("ascii")
    url = "./" + asset.name
    bootstrap = f'''let wasm;
try {{
    const payload = await fetch({json.dumps(url)}, {{integrity: {json.dumps(integrity)}}});
    if (!payload.ok || !payload.body) throw new Error("FigCraft WebAssembly download failed.");
    const stream = payload.body.pipeThrough(new DecompressionStream("gzip"));
    const response = new Response(stream, {{headers: {{"Content-Type": "application/wasm"}}}});
    wasm = await init({{module_or_path: response}});
}} catch (error) {{
    document.getElementById("figcraft_loading").textContent = "FigCraft could not load its web engine.";
    throw error;
}}'''
    index = site / "index.html"
    html = index.read_text(encoding="utf-8")
    original_url = re.escape("./" + module.name)
    html = replace_once(html, rf"const wasm = await init\(\{{ module_or_path: '{original_url}' \}}\);", bootstrap)
    preload = f'<link rel="preload" href="{url}" crossorigin="anonymous" integrity="{integrity}" as="fetch">'
    html = replace_once(html, rf'<link rel="preload" href="{original_url}"[^>]*>', preload)
    index.write_text(html, encoding="utf-8")

    transport = {
        "schema": "figcraft-wasm-transport/1",
        "encoding": "gzip",
        "module": {"name": module.name, "bytes": original_size, "sha256": original_hash},
        "asset": {"name": asset.name, "bytes": stored_size, "sha256": digest(asset, "sha256").hexdigest()},
    }
    with (site / "wasm-transport.json").open("x", encoding="utf-8") as receipt:
        json.dump(transport, receipt, indent=2)
        receipt.write("\n")
    module.unlink()
    print(f"{asset.name}: {stored_size} bytes ({original_size} bytes after decompression)")


if __name__ == "__main__":
    fit(Path(sys.argv[1]), int(sys.argv[2]))
