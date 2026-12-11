#!/usr/bin/env python3
"""Delegate routine subtasks from Codex (or any shell) to an isolated DeepSeek-V4.1-Flash worker.

Runs Codex CLI with an isolated CODEX_HOME (default: ~/.codex-deepseek) and --no-daemon so it
never reads or mutates the user's primary ~/.codex/auth.json or ~/.codex/config.toml.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any


MODEL_SLUG = "deepseek-flash"
MODEL_DISPLAY = "DeepSeek-V4.1-Flash"
ALLOWED_SANDBOXES = ("read-only", "workspace-write")
ALLOWED_EFFORTS = ("low", "medium", "high", "max")


def default_codex_home() -> Path:
    """Resolve isolated DeepSeek CODEX_HOME without touching ~/.codex."""
    env_home = os.environ.get("DEEPSEEK_CODEX_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".codex-deepseek"


def find_codex_bin() -> str:
    """Locate the Codex CLI binary portably."""
    env_bin = os.environ.get("CODEX_BIN", "").strip()
    if env_bin:
        return env_bin
    which_bin = shutil.which("codex")
    if which_bin:
        return which_bin
    local_bin = Path.home() / ".local" / "bin" / "codex"
    if local_bin.is_file():
        return str(local_bin)
    return "codex"


def ensure_isolated_config(codex_home: Path) -> tuple[Path, Path]:
    """Bootstrap isolated config.toml and models.json if missing; never overwrite existing files."""
    codex_home.mkdir(parents=True, exist_ok=True)
    models_path = codex_home / "models.json"
    config_path = codex_home / "config.toml"

    if not models_path.exists():
        catalog = {
            "models": [
                {
                    "slug": MODEL_SLUG,
                    "display_name": MODEL_DISPLAY,
                    "description": "DeepSeek V4.1 Flash via official Responses API",
                    "default_reasoning_level": "high",
                    "supported_reasoning_levels": [
                        {"effort": "low", "description": "Fast responses with lighter reasoning"},
                        {"effort": "medium", "description": "Balanced speed and reasoning depth"},
                        {"effort": "high", "description": "Greater reasoning depth"},
                        {"effort": "max", "description": "Maximum reasoning depth"},
                    ],
                    "shell_type": "unified_exec",
                    "visibility": "list",
                    "supported_in_api": True,
                    "priority": 1,
                    "include_skills_usage_instructions": True,
                    "include_plugin_usage_instructions": False,
                    "include_apps_usage_instructions": False,
                    "default_reasoning_summary": "none",
                    "support_verbosity": False,
                    "default_verbosity": "low",
                    "apply_patch_tool_type": "freeform",
                    "truncation_policy": {"mode": "tokens", "limit": 10000},
                    "supports_image_detail_original": True,
                    "context_window": 1048576,
                    "max_context_window": 1048576,
                    "effective_context_window_percent": 95,
                    "experimental_supported_tools": [],
                    "input_modalities": ["text", "image"],
                    "supports_search_tool": False,
                    "supports_experimental_context": False,
                    "use_responses_lite": False,
                    "supports_reasoning_effort_updates": False,
                    "node_repl_auto_review_required": False,
                    "node_repl_disabled": True,
                    "base_instructions": (
                        "You are Codex, a pragmatic coding and technical assistant collaborating "
                        "with the user in their local workspace. Follow instructions carefully, "
                        "verify work with tools, and keep responses clear and concise."
                    ),
                }
            ]
        }
        models_path.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")

    if not config_path.exists():
        config_toml = (
            f'model = "{MODEL_SLUG}"\n'
            'model_provider = "deepseek"\n'
            'model_reasoning_effort = "high"\n'
            f'model_catalog_json = "{models_path}"\n\n'
            "[model_providers.deepseek]\n"
            'name = "DeepSeek"\n'
            'base_url = "https://api.deepseek.com"\n'
            'wire_api = "responses"\n'
            'env_key = "DEEPSEEK_API_KEY"\n'
        )
        config_path.write_text(config_toml, encoding="utf-8")

    return config_path, models_path


def load_api_key(codex_home: Path) -> str:
    """Read DEEPSEEK_API_KEY from environment or isolated key file."""
    env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if env_key:
        return env_key
    key_file = codex_home / ".deepseek_api_key"
    if key_file.is_file():
        return key_file.read_text(encoding="utf-8").strip()
    return ""


def build_command(
    codex_bin: str,
    prompt: str,
    workdir: str,
    sandbox: str = "read-only",
    effort: str = "medium",
    resume_thread_id: str | None = None,
    images: list[str] | None = None,
) -> list[str]:
    """Build exact `codex --no-daemon exec` or `exec resume` argument list."""
    if sandbox not in ALLOWED_SANDBOXES:
        raise ValueError(f"Unsupported sandbox mode: {sandbox}")
    if effort not in ALLOWED_EFFORTS:
        raise ValueError(f"Unsupported reasoning effort: {effort}")

    img_args: list[str] = []
    for img in images or []:
        img_args.extend(["-i", img])

    if resume_thread_id:
        return [
            codex_bin,
            "--no-daemon",
            "exec",
            "resume",
            resume_thread_id,
            "--json",
            "--skip-git-repo-check",
            "-c",
            f'sandbox_mode="{sandbox}"',
            "-c",
            'approval_policy="never"',
            "-c",
            f'model_reasoning_effort="{effort}"',
            *img_args,
            prompt,
        ]

    return [
        codex_bin,
        "--no-daemon",
        "exec",
        "--json",
        "--skip-git-repo-check",
        "-C",
        workdir,
        "-s",
        sandbox,
        "-c",
        'approval_policy="never"',
        "-c",
        f'model_reasoning_effort="{effort}"',
        *img_args,
        prompt,
    ]


def parse_jsonl_events(lines: list[str]) -> dict[str, Any]:
    """Parse `codex exec --json` stdout lines into a compact structured summary."""
    thread_id: str | None = None
    messages: list[str] = []
    commands_by_id: dict[str, dict[str, Any]] = {}
    command_order: list[str] = []
    file_changes: list[Any] = []
    usage: dict[str, Any] | None = None
    errors: list[str] = []

    for raw in lines:
        line = raw.strip()
        if not line.startswith("{"):
            continue
        try:
            evt = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(evt, dict):
            continue

        evt_type = evt.get("type")
        if evt_type == "thread.started":
            tid = evt.get("thread_id")
            if tid:
                thread_id = str(tid)
        elif evt_type in ("item.started", "item.updated", "item.completed"):
            item = evt.get("item")
            if not isinstance(item, dict):
                continue
            item_type = item.get("type")
            item_id = str(item.get("id") or f"item_{len(command_order)}")
            if item_type == "agent_message" and evt_type == "item.completed":
                text = str(item.get("text") or item.get("content") or "").strip()
                if text:
                    messages.append(text)
            elif item_type == "command_execution":
                if item_id not in commands_by_id:
                    command_order.append(item_id)
                commands_by_id[item_id] = {
                    "command": item.get("command", ""),
                    "exit_code": item.get("exit_code"),
                    "status": item.get("status", ""),
                }
            elif item_type == "file_change" and evt_type == "item.completed":
                if item.get("changes"):
                    file_changes.extend(item["changes"])
                elif item.get("file_path"):
                    file_changes.append({"path": item["file_path"], "kind": "edit"})
        elif evt_type == "turn.completed":
            if isinstance(evt.get("usage"), dict):
                usage = evt["usage"]
        elif evt_type == "error":
            msg = str(evt.get("message") or "")
            if msg and not msg.startswith("Reconnecting..."):
                errors.append(msg)
        elif evt_type == "turn.failed":
            err_obj = evt.get("error") or {}
            msg = str(err_obj.get("message") or "DeepSeek turn failed")
            errors.append(msg)

    return {
        "thread_id": thread_id,
        "answer": "\n\n".join(messages).strip(),
        "commands": [commands_by_id[cid] for cid in command_order],
        "file_changes": file_changes,
        "usage": usage,
        "error": errors[-1] if errors else None,
    }


def resolve_prompt(args: argparse.Namespace) -> str:
    """Resolve prompt from positional arg, --prompt-file, or stdin '-'."""
    if args.prompt_file:
        return Path(args.prompt_file).read_text(encoding="utf-8").strip()
    if args.prompt == "-":
        return sys.stdin.read().strip()
    return (args.prompt or "").strip()


def run_delegate(args: argparse.Namespace) -> int:
    codex_home = default_codex_home()
    config_path, models_path = ensure_isolated_config(codex_home)

    if args.init_only:
        payload = {
            "ok": True,
            "codex_home": str(codex_home),
            "config_path": str(config_path),
            "models_path": str(models_path),
            "api_key_configured": bool(load_api_key(codex_home)),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    prompt = resolve_prompt(args)
    if not prompt:
        print("Error: prompt is required (pass positional text, --prompt-file, or '-').", file=sys.stderr)
        return 2

    api_key = load_api_key(codex_home)
    if not api_key:
        msg = (
            f"DeepSeek API key not found. Set DEEPSEEK_API_KEY or save your key to "
            f"{codex_home / '.deepseek_api_key'} (chmod 600)."
        )
        if args.json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        else:
            print(f"Error: {msg}", file=sys.stderr)
        return 1

    workdir = os.path.abspath(os.path.expanduser(args.workdir))
    if not os.path.isdir(workdir):
        msg = f"Working directory does not exist: {workdir}"
        if args.json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        else:
            print(f"Error: {msg}", file=sys.stderr)
        return 2

    codex_bin = find_codex_bin()
    cmd = build_command(
        codex_bin=codex_bin,
        prompt=prompt,
        workdir=workdir,
        sandbox=args.sandbox,
        effort=args.effort,
        resume_thread_id=args.resume,
        images=args.image,
    )

    local_bin = str(Path.home() / ".local" / "bin")
    env = {
        **os.environ,
        "CODEX_HOME": str(codex_home),
        "DEEPSEEK_API_KEY": api_key,
        "PATH": f"{local_bin}:{os.environ.get('PATH', '')}",
    }

    try:
        proc = subprocess.run(
            cmd,
            cwd=workdir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=args.timeout,
            check=False,
        )
    except FileNotFoundError:
        msg = f"Codex binary not found: {codex_bin}"
        if args.json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        else:
            print(f"Error: {msg}", file=sys.stderr)
        return 127
    except subprocess.TimeoutExpired:
        msg = f"DeepSeek worker timed out after {args.timeout}s"
        if args.json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        else:
            print(f"Error: {msg}", file=sys.stderr)
        return 124

    parsed = parse_jsonl_events(proc.stdout.splitlines())
    if not parsed["error"] and proc.returncode != 0:
        stderr_lines = [
            ln.strip() for ln in proc.stderr.splitlines() if ln.strip() and not ln.startswith("WARNING:")
        ]
        parsed["error"] = stderr_lines[-1] if stderr_lines else f"Codex exited with code {proc.returncode}"

    ok = proc.returncode == 0 and not parsed["error"]

    if args.out and parsed["answer"]:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(parsed["answer"] + "\n", encoding="utf-8")

    result = {
        "ok": ok,
        "model": MODEL_SLUG,
        "thread_id": parsed["thread_id"],
        "answer": parsed["answer"],
        "commands": parsed["commands"],
        "file_changes": parsed["file_changes"],
        "usage": parsed["usage"],
        "error": parsed["error"],
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if parsed["answer"]:
            print(parsed["answer"])
        if parsed["file_changes"]:
            print("\n[DeepSeek File Changes]")
            for ch in parsed["file_changes"]:
                print(f"- {ch}")
        if parsed["commands"]:
            print(f"\n[DeepSeek Commands Executed: {len(parsed['commands'])}]")
            for cm in parsed["commands"]:
                print(f"- `{cm['command']}` (exit={cm['exit_code']})")
        if parsed["thread_id"]:
            print(f"\n[DeepSeek Thread ID: {parsed['thread_id']}]")
        if parsed["error"]:
            print(f"\n[DeepSeek Error] {parsed['error']}", file=sys.stderr)

    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Delegate routine subtasks to an isolated DeepSeek-V4.1-Flash Codex worker."
    )
    parser.add_argument("prompt", nargs="?", help="Task prompt (or '-' to read from stdin)")
    parser.add_argument("--prompt-file", help="Read prompt text from a file")
    parser.add_argument("--workdir", default=".", help="Working directory for the DeepSeek worker")
    parser.add_argument(
        "--sandbox",
        choices=ALLOWED_SANDBOXES,
        default="read-only",
        help="Sandbox policy (default: read-only)",
    )
    parser.add_argument(
        "--effort",
        choices=ALLOWED_EFFORTS,
        default="medium",
        help="Reasoning effort (default: medium)",
    )
    parser.add_argument("--resume", help="Resume an existing DeepSeek thread_id")
    parser.add_argument("-i", "--image", action="append", default=[], help="Attach image file (repeatable)")
    parser.add_argument("--timeout", type=int, default=300, help="Timeout in seconds (default: 300)")
    parser.add_argument("--out", help="Optional path to write the final answer")
    parser.add_argument("--json", action="store_true", help="Output structured JSON")
    parser.add_argument(
        "--init-only",
        action="store_true",
        help="Initialize isolated ~/.codex-deepseek config files and exit",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return run_delegate(args)


if __name__ == "__main__":
    raise SystemExit(main())
