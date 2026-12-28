#!/usr/bin/env python3
"""Expands --launch-config=<name> inside `flutter run` arguments, from the closest .vscode/launch.json that has it.
launch-config.py <app dir> <args...>   prints the arguments, each ended by NUL

Used by g2-launch.sh right before it starts the app, so dart-define values never sit in the cached command, the args
file or the runner's logs. Errors name the config and the file, never a value.
"""
import json
import os
import re
import sys
from pathlib import Path

FLAG = "--launch-config="
STRING = r'("(?:\\.|[^"\\])*")'


def fail(msg):
    sys.exit(f"launch config: {msg}")


def read_jsonc(path):
    text = re.sub(STRING + r"|//[^\n]*|/\*.*?\*/", lambda m: m[1] or "", path.read_text(), flags=re.S)
    text = re.sub(STRING + r"|,(?=\s*[}\]])", lambda m: m[1] or "", text)
    try:
        return json.loads(text, strict=False)
    except ValueError:
        fail(f"{path} não é um JSON válido")


def find(app, name):
    """(workspace dir, config). In a monorepo the file sits at the root, above the app."""
    for d in (app, *app.parents):
        path = d / ".vscode" / "launch.json"
        if path.is_file():
            for c in read_jsonc(path).get("configurations") or []:
                if c.get("name") == name:
                    return d, c
        if (d / ".git").exists():
            break
    fail(f'"{name}" não encontrada em .vscode/launch.json, de {app} até a raiz do repo')


def names(args, *flags):
    return any(a in flags or a.startswith(tuple(f"{f}=" for f in flags if f.startswith("--"))) for a in args)


def without_device(args):
    """The device is the target G2 asked for, not the one the editor would pick."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in ("-d", "--device-id"):
            skip = True
        elif not a.startswith("--device-id="):
            out.append(a)
    return out


def expand(app, name, others):
    ws, cfg = find(app, name)

    def var(value):
        value = str(value).replace("${workspaceFolder}", str(ws))
        if re.search(r"\$\{\w+", value):
            fail(f'"{name}" usa uma variável que só o editor resolve')
        return value

    args = without_device([var(a) for a in [*(cfg.get("toolArgs") or []), *(cfg.get("args") or [])]])
    if not cfg.get("program") or names([*others, *args], "-t", "--target"):
        return args
    program = Path(os.path.normpath(ws / var(cfg.get("cwd") or ".") / var(cfg["program"])))
    if not program.exists():
        program = Path(os.path.normpath(ws / var(cfg["program"])))
    if not program.exists():
        fail(f'"{name}" aponta para {cfg["program"]}, que não existe')
    if not program.is_relative_to(app):
        fail(f'"{name}" é de outro app: {cfg["program"]} está fora de {app}')
    return args if program.is_dir() else [*args, "-t", str(program.relative_to(app))]


def main():
    app, args = Path(sys.argv[1]).resolve(), sys.argv[2:]
    others = [a for a in args if not a.startswith(FLAG)]
    out = [x for a in args for x in (expand(app, a[len(FLAG):], others) if a.startswith(FLAG) else [a])]
    sys.stdout.write("".join(f"{x}\0" for x in out))


if __name__ == "__main__":
    main()
