"""Check that the installable package and the public source agree."""
import asyncio
import hashlib
import io
import json
import sys
import tarfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlparse

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
NAME = "saferagenticai-mcp"
VERSION = "0.4.8"
DIGESTS = {
    "bdist_wheel": "eb760db9fa550df578d3882ce886037e6553919f518757c947415f7247dada55",
    "sdist": "c5a835f150b0b91e88b90fdf33fd3d5555fd0471d3ae0151bcd832f1b9084571",
}


def read(url, host):
    assert urlparse(url).netloc == host and url.startswith("https://")
    with urllib.request.urlopen(url, timeout=30) as response:
        assert response.url == url
        return response.read()


def check_files():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    manifest = json.loads((ROOT / "server.json").read_bytes())
    package, = manifest["packages"]
    assert package["registryType"] == "pypi"
    assert project["project"]["name"] == package["identifier"] == NAME
    assert project["project"]["version"] == manifest["version"] == package["version"] == VERSION
    assert project["tool"]["saferagenticai"]["release"]["published-version"] == VERSION
    assert manifest["name"] == "io.github.NellInc/" + NAME
    assert json.loads((ROOT / "mcpb/manifest.json").read_bytes())["version"] == VERSION
    release = json.loads(read(f"https://pypi.org/pypi/{NAME}/{VERSION}/json", "pypi.org"))
    assert release["info"]["license_expression"] == "MIT"
    assert "mcp-name: " + manifest["name"] in release["info"]["description"]
    assert len(release["urls"]) == 2
    assert {f["packagetype"] for f in release["urls"]} == set(DIGESTS)
    files = {
        p.relative_to(ROOT).as_posix(): p.read_bytes()
        for p in (ROOT / "saferagenticai_mcp").rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }
    assert len(files) == 254
    for artifact in release["urls"]:
        kind = artifact["packagetype"]
        data = read(artifact["url"], "files.pythonhosted.org")
        assert not artifact["yanked"]
        assert hashlib.sha256(data).hexdigest() == DIGESTS[kind] == artifact["digests"]["sha256"]
        if kind == "bdist_wheel":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                mirror = {n: z.read(n) for n in z.namelist() if n.startswith("saferagenticai_mcp/")}
        else:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
                mirror = {m.name.split("/", 1)[1]: t.extractfile(m).read() for m in t
                          if m.isfile() and m.name.startswith(f"saferagenticai_mcp-{VERSION}/saferagenticai_mcp/")}
        assert mirror == files, f"{kind} differs from the mirror"
    return manifest


async def smoke(manifest):
    server = StdioServerParameters(command=sys.executable, args=["-B", "-m", "saferagenticai_mcp.server"],
                                   cwd=str(ROOT), env={"MCP_TRANSPORT": "stdio"})
    async with stdio_client(server) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            info = (await client.initialize()).serverInfo.model_dump(by_alias=True, exclude_none=True)
            assert info["name"] == "saferagenticai"
            assert all(info[k] == manifest[k] for k in ("version", "websiteUrl", "icons"))
            tools = (await client.list_tools()).tools
            assert len(tools) == len({t.name for t in tools}) == 10


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without Python optimization")
    asyncio.run(asyncio.wait_for(smoke(check_files()), timeout=35))
    print("Both distributions, 254 runtime files, identity and 10 tools verified.")
