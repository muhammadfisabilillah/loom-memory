"""Plugin bundles (Claude Code / Gemini CLI / VS Code): manifests stay valid
and launch the same MCP server the CLI exposes."""

import asyncio
import json
import shutil
import unittest
from pathlib import Path

from loom import __version__

ROOT = Path(__file__).resolve().parent.parent
UVX_ARGS = ["--from", "loom-context-graph", "loom", "mcp"]


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class ClaudePluginManifestTest(unittest.TestCase):
    def test_manifest_identity_and_version(self):
        plugin = _load(ROOT / "claude-plugin" / ".claude-plugin" / "plugin.json")
        self.assertEqual(plugin["name"], "loom")
        self.assertEqual(plugin["version"], __version__)

    def test_mcp_server_launches_loom_via_uvx(self):
        mcp = _load(ROOT / "claude-plugin" / ".mcp.json")
        server = mcp["mcpServers"]["loom"]
        self.assertEqual(server["command"], "uvx")
        self.assertEqual(server["args"], UVX_ARGS)

    def test_commands_exist(self):
        for name in ("ask.md", "setup.md"):
            path = ROOT / "claude-plugin" / "commands" / name
            self.assertTrue(path.is_file(), path)
            self.assertIn("loom", path.read_text(encoding="utf-8").lower())


class GeminiExtensionManifestTest(unittest.TestCase):
    def test_manifest_identity_version_and_mcp(self):
        ext = _load(ROOT / "gemini-extension" / "gemini-extension.json")
        self.assertEqual(ext["name"], "loom")
        self.assertEqual(ext["version"], __version__)
        server = ext["mcpServers"]["loom"]
        self.assertEqual(server["command"], "uvx")
        self.assertEqual(server["args"], UVX_ARGS)
        self.assertEqual(ext["contextFileName"], "GEMINI.md")

    def test_context_file_exists_and_mentions_tools(self):
        context = ROOT / "gemini-extension" / "GEMINI.md"
        self.assertTrue(context.is_file())
        text = context.read_text(encoding="utf-8")
        self.assertIn("loom", text)
        self.assertIn("pending", text)


class VsCodeExtensionManifestTest(unittest.TestCase):
    def test_package_json_commands_and_readme(self):
        pkg = _load(ROOT / "vscode-extension" / "package.json")
        self.assertEqual(pkg["version"], __version__)
        commands = {c["command"] for c in pkg["contributes"]["commands"]}
        self.assertTrue({"loom.showContext", "loom.ask", "loom.audit",
                         "loom.setup", "loom.captureCommits",
                         "loom.reviewPending"} <= commands)
        self.assertTrue((ROOT / "vscode-extension" / "README.md").is_file())
        self.assertTrue((ROOT / "vscode-extension" / "LICENSE").is_file())


class OpenCodePluginManifestTest(unittest.TestCase):
    def test_package_shape_and_entrypoint(self):
        pkg = _load(ROOT / "opencode-plugin" / "package.json")
        self.assertEqual(pkg["name"], "opencode-loom-plugin")
        self.assertEqual(pkg["version"], __version__)
        self.assertEqual(pkg["exports"]["."], "./src/index.ts")
        self.assertIn("@opencode/plugin", pkg["dependencies"])

    def test_source_registers_mcp_commands_and_context_hook(self):
        src = (ROOT / "opencode-plugin" / "src" / "index.ts").read_text(encoding="utf-8")
        self.assertIn('Plugin.define({', src)
        self.assertIn('id: "loom"', src)
        self.assertIn("ctx.mcp.transform", src)
        self.assertIn('"loom-ask"', src)
        self.assertIn('"loom-setup"', src)
        self.assertIn('ctx.session.hook("context"', src)
        self.assertIn("loom-context-graph", src)  # uvx one-click launch


class McpRegistryServerJsonTest(unittest.TestCase):
    def test_server_json_shape_for_pypi_listing(self):
        server = _load(ROOT / "server.json")
        self.assertEqual(server["name"],
                         "io.github.muhammadfisabilillah/loom-context-graph")
        self.assertEqual(server["version"], __version__)
        self.assertEqual(server["repository"]["source"], "github")
        self.assertIn("github.com/muhammadfisabilillah/loom-memory",
                      server["repository"]["url"])
        package = server["packages"][0]
        self.assertEqual(package["registryType"], "pypi")
        self.assertEqual(package["identifier"], "loom-context-graph")
        self.assertEqual(package["transport"]["type"], "stdio")


class ClaudeHookAndDemoAssetTest(unittest.TestCase):
    def test_session_start_hook_runs_loom_status(self):
        hooks = _load(ROOT / "claude-plugin" / "hooks" / "hooks.json")
        entries = hooks["hooks"]["SessionStart"]
        commands = [h["command"] for e in entries for h in e["hooks"]]
        self.assertTrue(any("loom" in c and "status" in c for c in commands), commands)

    def test_demo_svg_is_real_terminal_output(self):
        svg = (ROOT / "docs" / "demo" / "loom-demo.svg").read_text(encoding="utf-8")
        self.assertIn("<svg", svg)
        self.assertIn("$ loom ask", svg)
        self.assertIn("$ loom status", svg)


class ClaudeMarketplaceTest(unittest.TestCase):
    def test_marketplace_points_at_local_plugin(self):
        market = _load(ROOT / ".claude-plugin" / "marketplace.json")
        self.assertEqual(market["owner"]["name"], "muhammadfisabilillah")
        entry = market["plugins"][0]
        self.assertEqual(entry["name"], "loom")  # must match plugin.json name
        plugin_dir = ROOT / entry["source"].removeprefix("./")
        manifest = _load(plugin_dir / ".claude-plugin" / "plugin.json")
        self.assertEqual(manifest["name"], entry["name"])
        self.assertEqual(entry["version"], __version__)

    def test_vscode_icon_is_a_real_128px_png(self):
        icon = ROOT / "vscode-extension" / "icon.png"
        data = icon.read_bytes()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        # IHDR width/height are big-endian uint32 at fixed offsets 16/20.
        self.assertEqual(int.from_bytes(data[16:20], "big"), 128)
        self.assertEqual(int.from_bytes(data[20:24], "big"), 128)


@unittest.skipUnless(shutil.which("uvx"), "uvx not installed (plugin one-click path)")
class UvxLaunchSmokeTest(unittest.TestCase):
    def test_manifest_command_starts_an_mcp_server_with_ask_tool(self):
        async def run():
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client

            params = StdioServerParameters(command="uvx", args=UVX_ARGS)
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return {t.name for t in (await session.list_tools()).tools}

        tools = asyncio.run(run())
        self.assertIn("ask", tools)
        self.assertIn("context", tools)


if __name__ == "__main__":
    unittest.main()
