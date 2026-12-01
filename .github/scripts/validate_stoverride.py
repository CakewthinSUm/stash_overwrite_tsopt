#!/usr/bin/env python3
"""Validate the Stash overwrite configuration without downloading rule sets."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("PyYAML is required: pip install PyYAML")

TERMINALS = {"DIRECT", "REJECT"}
RULE_OPTIONS = {"no-resolve", "resolve"}
LOGICAL_RULE_TYPES = {"AND", "OR", "NOT"}
EXPECTED_REPLACED_SECTIONS = {"rule-providers", "proxy-groups", "rules"}
GROUP_TYPES = {"select", "url-test", "fallback", "load-balance", "ssid", "smart"}
PROVIDER_BEHAVIORS = {"classical", "domain"}
PROVIDER_FORMATS = {"text", "yaml", "mrs"}


def split_top_level(rule: str) -> list[str]:
    """Split a rule on commas that are not nested inside parentheses."""
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    for char in rule:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    parts.append("".join(current).strip())
    return parts


def parse_rules(config: dict) -> list[list[str]]:
    rules: list[list[str]] = []
    for index, raw in enumerate(config["rules"], start=1):
        if not isinstance(raw, str):
            raise ValueError(f"rules[{index}] must be a string")
        parts = split_top_level(raw)
        if parts[0].upper() == "MATCH":
            if len(parts) < 2:
                raise ValueError(f"rules[{index}] has no MATCH target")
            rules.append([*parts[:2]])
            continue
        if parts[0].upper() in LOGICAL_RULE_TYPES:
            if len(parts) != 3 or not parts[1].startswith("(") or not parts[1].endswith(")"):
                raise ValueError(f"rules[{index}] has malformed logical rule: {raw!r}")
            rules.append([parts[0], parts[1], parts[2]])
            continue
        options = [part for part in parts[3:] if part in RULE_OPTIONS]
        if len(options) != len(parts[3:]):
            raise ValueError(f"rules[{index}] has unknown options: {raw!r}")
        if len(parts) < 3:
            raise ValueError(f"rules[{index}] is too short: {raw!r}")
        rules.append([*parts[:3], *options])
    return rules


def check_structure(config: dict) -> list[str]:
    errors: list[str] = []

    for key in ("name", "proxies", "rule-providers", "proxy-groups", "rules"):
        if key not in config:
            errors.append(f"missing top-level key: {key}")
    if errors:
        return errors

    for key in EXPECTED_REPLACED_SECTIONS:
        section = config[key]
        if not isinstance(section, (dict, list)) or not section:
            errors.append(f"{key} must be a non-empty mapping/list")

    seen: set[str] = set()
    for index, proxy in enumerate(config["proxies"]):
        name = proxy.get("name") if isinstance(proxy, dict) else None
        if not name or not isinstance(name, str):
            errors.append(f"proxies[{index}] has no valid name")
        elif name in seen:
            errors.append(f"duplicate proxy name: {name}")
        else:
            seen.add(name)

    for index, provider in enumerate(config["rule-providers"].values()):
        if not isinstance(provider, dict):
            errors.append(f"rule-providers entry {index} must be a mapping")
            continue
        for key in ("behavior", "format", "url", "interval"):
            if key not in provider:
                errors.append(f"rule-providers entry {index} missing {key}")
        behavior = provider.get("behavior")
        if behavior is not None and behavior not in PROVIDER_BEHAVIORS:
            errors.append(f"rule-providers entry {index} has unknown behavior: {behavior}")
        fmt = provider.get("format")
        if fmt is not None and fmt not in PROVIDER_FORMATS:
            errors.append(f"rule-providers entry {index} has unknown format: {fmt}")

    seen = set()
    for index, group in enumerate(config["proxy-groups"]):
        if not isinstance(group, dict):
            errors.append(f"proxy-groups[{index}] must be a mapping")
            continue
        name = group.get("name")
        if not name or not isinstance(name, str):
            errors.append(f"proxy-groups[{index}] has no valid name")
        elif name in seen:
            errors.append(f"duplicate proxy group name: {name}")
        else:
            seen.add(name)
        group_type = group.get("type")
        if group_type not in GROUP_TYPES:
            errors.append(f"proxy group {name!r} has unsupported type: {group_type!r}")
        members = group.get("proxies") or []
        if not isinstance(members, list):
            errors.append(f"proxy group {name!r} has a non-list proxies field")

    return errors


def check_references(config: dict, rules: list[list[str]], text: str) -> list[str]:
    errors: list[str] = []
    groups = {group["name"] for group in config["proxy-groups"] if isinstance(group, dict) and group.get("name")}
    proxies = {proxy["name"] for proxy in config["proxies"] if isinstance(proxy, dict) and proxy.get("name")}
    known_targets = groups | proxies | TERMINALS

    for group in config["proxy-groups"]:
        name = group.get("name", "<unknown>")
        for member in group.get("proxies") or []:
            if member not in known_targets:
                errors.append(f"proxy group {name!r} references unknown proxy/group: {member!r}")

    rule_providers = set(config["rule-providers"])
    for index, rule in enumerate(rules, start=1):
        kind, argument, target = (rule + [""])[:3]
        if kind.upper() == "MATCH":
            target = argument
        if target not in known_targets:
            errors.append(f"rules[{index}] references unknown target: {target!r}")
        if kind.upper() == "RULE-SET" and argument not in rule_providers:
            errors.append(f"rules[{index}] references unknown rule provider: {argument!r}")

    for section in EXPECTED_REPLACED_SECTIONS:
        if not re.search(rf"^{section}:.*#!replace", text, re.MULTILINE):
            errors.append(f"{section} is missing the #!replace marker")

    return errors


def check_order(rules: list[list[str]]) -> list[str]:
    errors: list[str] = []

    def first_index(kind: str, argument: str) -> int | None:
        for index, rule in enumerate(rules):
            if rule[0].upper() == kind.upper() and rule[1] == argument:
                return index
        return None

    apns_provider = first_index("RULE-SET", "rp-APNs")
    cn_direct = first_index("GEOIP", "CN")
    steam_cdn = first_index("RULE-SET", "rp-SteamCDN")
    steam = first_index("GEOSITE", "steam")

    for label, before, after in (
        ("APNs rule provider before GEOIP,CN", apns_provider, cn_direct),
        ("Steam CDN rule before GEOSITE,steam", steam_cdn, steam),
    ):
        if before is None:
            errors.append(f"missing prerequisite rule for: {label}")
        elif after is None:
            errors.append(f"missing target rule for: {label}")
        elif before > after:
            errors.append(f"rule order violated: {label}")

    if not any(rule[0].upper() == "MATCH" for rule in rules):
        errors.append("rules have no MATCH fallback")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", nargs="?", default="Stash-main.stoverride", type=Path)
    parser.add_argument("--no-network", action="store_true", help="reserved for offline use; network is never used")
    args = parser.parse_args()

    text = args.config.read_text(encoding="utf-8")
    try:
        config = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        print(f"FAIL: invalid YAML: {exc}", file=sys.stderr)
        return 1
    if not isinstance(config, dict):
        print("FAIL: top-level YAML value must be a mapping", file=sys.stderr)
        return 1

    errors = check_structure(config)
    rules: list[list[str]] = []
    if not errors:
        try:
            rules = parse_rules(config)
        except ValueError as exc:
            errors.append(str(exc))
        errors.extend(check_references(config, rules, text))
        errors.extend(check_order(rules))

    if errors:
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        return 1

    print(
        f"OK: {len(config['proxies'])} proxies, "
        f"{len(config['proxy-groups'])} groups, {len(rules)} rules, "
        f"{len(config['rule-providers'])} rule providers"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
