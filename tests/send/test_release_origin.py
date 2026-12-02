"""MBR-13, M4-15: the release build talks to the production Render API service and nowhere else."""
import ast
import pathlib

from paddock_member import api
from paddock_member import config as member_config

PRODUCTION_API = "https://paddock-api-ec9c.onrender.com"  # Render service paddock-api (M4-15, deployment §1)


def _shipped_constants():
    """`BUILD` and `RELEASE_ORIGIN` as written in api.py (the `env` fixture switches the loaded module to dev)."""
    tree = ast.parse(pathlib.Path(api.__file__).read_text())
    return {t.id: node.value.value for node in tree.body if isinstance(node, ast.Assign)
            for t in node.targets if isinstance(t, ast.Name) and isinstance(node.value, ast.Constant)}


def test_release_origin_is_render_api(env, monkeypatch):
    """MBR-13, M4-15: the shipped build is a release build pinned to the Render API origin; a PADDOCK_API_URL or a
    config `api_url` does not move it."""
    shipped = _shipped_constants()
    assert (shipped["BUILD"], shipped["RELEASE_ORIGIN"]) == ("release", PRODUCTION_API)

    monkeypatch.setattr(api, "BUILD", shipped["BUILD"])
    monkeypatch.setenv("PADDOCK_API_URL", "https://elsewhere.example.com")
    member_config.write_json_atomic(member_config.config_path(), {"schema": 1, "api_url": "https://other.example"})
    assert api.api_origin() == PRODUCTION_API
    assert api.Api().origin == PRODUCTION_API
