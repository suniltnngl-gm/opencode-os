"""Provider/CLI-neutral execution adapters for Context Gateway memory interpretation."""
from __future__ import annotations
import os, shutil, subprocess
from pathlib import Path
from typing import Any

class AdapterError(RuntimeError):
    pass

def _binary(config: dict[str, Any]) -> str:
    command=str(config.get("command") or config.get("cli") or "").strip()
    if not command:
        raise AdapterError("Provider adapter has no CLI command")
    resolved=shutil.which(command)
    if not resolved:
        raise AdapterError(f"CLI executable not found: {command}")
    return resolved

def _run_opencode(config: dict[str, Any], prompt: str, session_id: str,
                  timeout: int) -> dict[str, Any]:
    binary=_binary(config)
    model=config.get("model")
    agent=config.get("agent","build")
    command=[binary,"run","--session",session_id,"--fork"]
    if model: command += ["--model",str(model)]
    if agent: command += ["--agent",str(agent)]
    command += ["--format","json",prompt]
    completed=subprocess.run(command,capture_output=True,text=True,encoding="utf-8",
                              errors="replace",check=False,timeout=timeout if timeout>0 else None)
    if completed.returncode:
        raise AdapterError(f"OpenCode CLI exited {completed.returncode}: {(completed.stderr or completed.stdout)[-1200:]}")
    from context_orchestrator import extract_model_text
    # Preserve the existing OpenCode JSON event extraction contract.
    import tempfile
    with tempfile.TemporaryDirectory(prefix="memory-opencode-") as tmp:
        log=Path(tmp)/"events.jsonl"
        log.write_text(completed.stdout,encoding="utf-8")
        response=extract_model_text(log)
    if not response:
        raise AdapterError("OpenCode CLI returned no extractable assistant text")
    return {"text":response,"exit_code":completed.returncode,"cli":"opencode",
            "model":model,"stderr_excerpt":(completed.stderr or "")[-500:]}

def _run_codex(config: dict[str, Any], prompt: str, timeout: int) -> dict[str, Any]:
    binary=_binary(config)
    model=config.get("model")
    sandbox=config.get("sandbox","read-only")
    if sandbox not in ("read-only","workspace-write","danger-full-access"):
        raise AdapterError(f"Unsupported Codex sandbox policy: {sandbox}")
    with __import__("tempfile").TemporaryDirectory(prefix="memory-codex-") as tmp:
        output=Path(tmp)/"last-message.txt"
        command=[binary,"exec","--json","--sandbox",sandbox,"--skip-git-repo-check",
                 "--output-last-message",str(output)]
        if model: command += ["--model",str(model)]
        if config.get("profile"): command += ["--profile",str(config["profile"])]
        # Deliberately execute outside the project tree. Memory interpretation is read-only
        # and the complete evidence pack is passed over stdin.
        completed=subprocess.run(command+["-"],input=prompt,capture_output=True,text=True,
                                  encoding="utf-8",errors="replace",cwd=tmp,check=False,
                                  timeout=timeout if timeout>0 else None)
        if completed.returncode:
            detail=(completed.stderr or completed.stdout or "no CLI diagnostic")[-1600:]
            raise AdapterError(f"Codex CLI exited {completed.returncode}: {detail}")
        if not output.is_file():
            raise AdapterError("Codex CLI completed without creating --output-last-message")
        response=output.read_text(encoding="utf-8",errors="replace").strip()
        if not response:
            raise AdapterError("Codex CLI final-message file was empty")
        return {"text":response,"exit_code":completed.returncode,"cli":"codex",
                "model":model or "codex-config-default",
                "stderr_excerpt":(completed.stderr or "")[-500:],
                "jsonl_event_count":sum(1 for line in completed.stdout.splitlines() if line.strip())}


def _run_agy(config: dict[str, Any], prompt: str, timeout: int) -> dict[str, Any]:
    binary=_binary(config)
    mode=config.get("mode","plan")
    if mode != "plan":
        raise AdapterError("Agy memory adapter permits only --mode plan")
    if config.get("sandbox",True) is not True:
        raise AdapterError("Agy memory adapter requires --sandbox")
    model=config.get("model")
    command=[binary,"--print","--output-format","text","--mode","plan","--sandbox",
             "--disable-slash-commands","--print-timeout","0"]
    if model: command += ["--model",str(model)]
    if config.get("agent"): command += ["--agent",str(config["agent"])]
    effort=config.get("effort")
    if effort:
        if effort not in ("low","medium","high","xhigh","max"):
            raise AdapterError(f"Unsupported Agy reasoning effort: {effort}")
        command += ["--effort",str(effort)]
    with __import__("tempfile").TemporaryDirectory(prefix="memory-agy-") as tmp:
        completed=subprocess.run(command+[prompt],capture_output=True,text=True,encoding="utf-8",
                                  errors="replace",cwd=tmp,check=False,
                                  timeout=timeout if timeout>0 else None)
    if completed.returncode:
        detail=(completed.stderr or completed.stdout or "no CLI diagnostic")[-1600:]
        raise AdapterError(f"Agy CLI exited {completed.returncode}: {detail}")
    response=completed.stdout.strip()
    if not response:
        raise AdapterError("Agy CLI returned empty output")
    return {"text":response,"exit_code":completed.returncode,"cli":"agy",
            "model":model or "agy-config-default",
            "stderr_excerpt":(completed.stderr or "")[-500:]}


def _run_cline(config: dict[str, Any], prompt: str, timeout: int) -> dict[str, Any]:
    binary=_binary(config)
    if config.get("auto_approve",False) is not False:
        raise AdapterError("Cline memory adapter refuses automatic tool approval")
    mode=config.get("mode","plan")
    if mode != "plan":
        raise AdapterError("Cline memory adapter permits only --plan")
    model=config.get("model")
    command=[binary,"--plan","--auto-approve","false","--json"]
    if model: command += ["--model",str(model)]
    if config.get("provider"): command += ["--provider",str(config["provider"])]
    with __import__("tempfile").TemporaryDirectory(prefix="memory-cline-") as tmp:
        command += ["--cwd",tmp,"--timeout",str(timeout if timeout>0 else 120),prompt]
        completed=subprocess.run(command,capture_output=True,text=True,encoding="utf-8",
                                  errors="replace",cwd=tmp,check=False,
                                  timeout=(timeout+15) if timeout>0 else None)
    if completed.returncode:
        detail=(completed.stderr or completed.stdout or "no CLI diagnostic")[-1600:]
        raise AdapterError(f"Cline CLI exited {completed.returncode}: {detail}")
    response=completed.stdout.strip()
    if not response:
        raise AdapterError("Cline CLI returned empty output")
    return {"text":response,"exit_code":completed.returncode,"cli":"cline",
            "model":model or "cline-config-default",
            "stderr_excerpt":(completed.stderr or "")[-500:]}


def _run_copilot(config: dict[str, Any], prompt: str, timeout: int) -> dict[str, Any]:
    # Copilot CLI documents --allow-all-tools as required for non-interactive mode.
    # That grants automatic tool execution, so this adapter intentionally fails closed.
    raise AdapterError("Copilot CLI is registered but non-interactive memory execution is disabled: its documented print-mode contract requires --allow-all-tools, which this system will not enable")


def adapter_capabilities() -> dict[str, dict[str, Any]]:
    return {
        "opencode": {"available": True, "execution": "json-events", "policy": "configured agent"},
        "codex": {"available": True, "execution": "exec-json", "policy": "read-only sandbox default"},
        "agy": {"available": True, "installed_version_verified": True, "live_verified": False, "execution": "print-text", "policy": "plan + sandbox required"},
        "cline": {"available": True, "installed_version_verified": True, "live_verified": False, "execution": "json", "policy": "plan + auto-approve false required; npm install scripts remain blocked"},
        "copilot": {"available": False, "installed_version_verified": True, "live_verified": False, "execution": "print", "policy": "disabled; CLI requires allow-all-tools for non-interactive mode"},
    }

def run_provider(config: dict[str, Any], prompt: str, session_id: str,
                 timeout: int=0) -> dict[str, Any]:
    cli=str(config.get("cli") or "opencode").lower()
    if cli in ("opencode","opencode-cli"):
        return _run_opencode(config,prompt,session_id,timeout)
    if cli in ("codex","codex-cli"):
        return _run_codex(config,prompt,timeout)
    if cli in ("agy","agy-cli"):
        return _run_agy(config,prompt,timeout)
    if cli in ("cline","cline-cli"):
        return _run_cline(config,prompt,timeout)
    if cli in ("copilot","copilot-cli"):
        return _run_copilot(config,prompt,timeout)
    raise AdapterError(f"Unsupported CLI adapter: {cli}")
