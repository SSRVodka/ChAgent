#!/usr/bin/env python3
import argparse
import asyncio
import json
from pathlib import Path
from typing import Any, Protocol

import httpx


def _api_url(server: str) -> str:
    value = server.rstrip("/")
    if value.endswith("/api/teach-hub"):
        return value
    if value.endswith("/api/teach-hub/mcp"):
        return value[: -len("/mcp")]
    return f"{value}/api/teach-hub"


def _mcp_url(server: str) -> str:
    value = server.rstrip("/")
    if value.endswith("/api/teach-hub/mcp"):
        return f"{value}/"
    if value.endswith("/api/teach-hub"):
        return f"{value}/mcp/"
    return f"{value}/api/teach-hub/mcp/"


def _json_payload(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("JSON root must be an object")
    tags = data.get("tags") or []
    if isinstance(tags, str):
        tags = [tag.strip() for tag in tags.split(",") if tag.strip()]
    elif not isinstance(tags, list):
        tags = []
    return {
        "name": data.get("name", ""),
        "summary": data.get("summary") or data.get("description") or "",
        "author": data.get("author") or data.get("source") or "",
        "uploader_name": data.get("uploader_name") or data.get("uploader") or "",
        "tags": tags,
        "version": data.get("version") or data.get("latest_version") or "1.0.0",
        "skill_md": data.get("skill_md") or data.get("content") or data.get("markdown") or "",
    }


def _http_error(error: httpx.HTTPStatusError) -> str:
    try:
        detail = error.response.json().get("detail")
    except (ValueError, AttributeError):
        detail = error.response.text
    return str(detail or error)


class TeachHubClient(Protocol):
    async def search_skills(self, query: str, tag: str) -> list[dict]:
        ...

    async def upload_json(self, path: Path) -> dict:
        ...

    async def download_skill(self, slug: str, markdown: bool) -> Any:
        ...


class StandardTeachHubClient:
    """Client for the normal Teach Hub HTTP API."""

    def __init__(self, server: str):
        self.base_url = _api_url(server)

    async def search_skills(self, query: str, tag: str) -> list[dict]:
        async with httpx.AsyncClient(base_url=self.base_url, timeout=30) as client:
            response = await client.get("/skills", params={"query": query, "tag": tag})
            response.raise_for_status()
            return response.json()

    async def upload_json(self, path: Path) -> dict:
        async with httpx.AsyncClient(base_url=self.base_url, timeout=30) as client:
            files = {"file": (path.name, path.read_bytes(), "application/json")}
            response = await client.post("/skills/upload/json", files=files)
            response.raise_for_status()
            return response.json()

    async def download_skill(self, slug: str, markdown: bool) -> Any:
        endpoint = f"/skills/{slug}/skill.md" if markdown else f"/skills/{slug}/download"
        async with httpx.AsyncClient(base_url=self.base_url, timeout=30) as client:
            response = await client.get(endpoint)
            response.raise_for_status()
            return response.text if markdown else response.json()


class MCPTeachHubClient:
    """Client for the Teach Hub MCP Streamable HTTP tools."""

    def __init__(self, server: str):
        self.url = _mcp_url(server)

    async def _call_tool(self, name: str, arguments: dict) -> Any:
        try:
            from mcp import ClientSession
            from mcp.client.streamable_http import streamablehttp_client
        except ImportError as exc:
            raise SystemExit("MCP client support requires the mcp package. Install backend requirements first.") from exc

        async with streamablehttp_client(self.url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments)
        return self._tool_payload(result)

    @staticmethod
    def _tool_payload(result: Any) -> Any:
        structured = getattr(result, "structuredContent", None)
        if structured is None:
            structured = getattr(result, "structured_content", None)
        if structured is not None:
            if isinstance(structured, dict) and set(structured) == {"result"}:
                return structured["result"]
            return structured

        content = getattr(result, "content", [])
        if not content:
            return None
        text = getattr(content[0], "text", "")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    async def search_skills(self, query: str, tag: str) -> list[dict]:
        return await self._call_tool("search_skills", {"query": query, "tag": tag}) or []

    async def upload_json(self, path: Path) -> dict:
        return await self._call_tool("upload_skill_package", _json_payload(path))

    async def download_skill(self, slug: str, markdown: bool) -> Any:
        tool_name = "download_skill_markdown" if markdown else "get_skill_package"
        return await self._call_tool(tool_name, {"slug": slug})


def _build_client(args: argparse.Namespace) -> TeachHubClient:
    if args.client == "standard":
        return StandardTeachHubClient(args.server)
    return MCPTeachHubClient(args.server)


async def list_skills(args: argparse.Namespace) -> None:
    try:
        skills = await _build_client(args).search_skills(args.query, args.tag)
    except httpx.HTTPStatusError as exc:
        raise SystemExit(_http_error(exc)) from exc
    for skill in skills:
        tags = ", ".join(skill.get("tags", []))
        rating = skill.get("average_rating") or 0
        print(f'{skill["slug"]}\t{skill["name"]}\tv{skill["latest_version"]}\t{rating:.1f}★\t{tags}')


async def upload_json(args: argparse.Namespace) -> None:
    try:
        skill = await _build_client(args).upload_json(Path(args.file))
    except httpx.HTTPStatusError as exc:
        raise SystemExit(_http_error(exc)) from exc
    if isinstance(skill, dict) and skill.get("error"):
        raise SystemExit(skill["error"])
    print(f'uploaded {skill["slug"]}: {skill["name"]}')


async def download_skill(args: argparse.Namespace) -> None:
    try:
        data = await _build_client(args).download_skill(args.slug, args.markdown)
    except httpx.HTTPStatusError as exc:
        raise SystemExit(_http_error(exc)) from exc
    if isinstance(data, dict) and data.get("error"):
        raise SystemExit(data["error"])
    if isinstance(data, str) and data == "Skill not found":
        raise SystemExit(data)

    output = Path(args.output) if args.output else Path(f"{args.slug}.md" if args.markdown else f"{args.slug}.json")
    if args.markdown:
        output.write_text(str(data), encoding="utf-8")
    else:
        output.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)


def main() -> None:
    parser = argparse.ArgumentParser(description="Teach Hub client")
    parser.add_argument("--server", default="http://localhost:8000", help="ChAgent server URL, Teach Hub API URL, or MCP URL")
    parser.add_argument(
        "--client",
        choices=["mcp", "standard"],
        default="mcp",
        help="Client implementation to use: MCP tools or the standard HTTP API",
    )
    sub = parser.add_subparsers(required=True)

    list_cmd = sub.add_parser("list", help="List hub skills")
    list_cmd.add_argument("--query", default="")
    list_cmd.add_argument("--tag", default="")
    list_cmd.set_defaults(func=list_skills)

    upload_cmd = sub.add_parser("upload-json", help="Upload a JSON skill package")
    upload_cmd.add_argument("file")
    upload_cmd.set_defaults(func=upload_json)

    download_cmd = sub.add_parser("download", help="Download a skill package")
    download_cmd.add_argument("slug")
    download_cmd.add_argument("-o", "--output")
    download_cmd.add_argument("--markdown", action="store_true", help="Download SKILL.md instead of JSON package")
    download_cmd.set_defaults(func=download_skill)

    args = parser.parse_args()
    asyncio.run(args.func(args))


if __name__ == "__main__":
    main()
