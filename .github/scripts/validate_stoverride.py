#!/usr/bin/env python3
"""Validate the Stash overwrite configuration without downloading rule sets."""

from __future__ import annotations

import argparse
import ipaddress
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
EXPECTED_REPLACED_SECTIONS = {"dns", "rule-providers", "proxy-groups", "rules"}
GROUP_TYPES = {"select", "url-test", "fallback", "load-balance", "ssid", "smart"}
PROVIDER_BEHAVIORS = {"classical", "domain", "ipcidr"}
PROVIDER_FORMATS = {"text", "yaml", "mrs"}
ARGUMENT_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
ARGUMENT_REFERENCE = re.compile(r"^\$\{args\.([A-Za-z][A-Za-z0-9_]*)\}$")
ARGUMENT_TYPES = {"input", "select", "switch"}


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


def parse_rule_text(raw: str, index: int) -> list[str]:
    """Parse one rule string into normalized parts."""
    parts = split_top_level(raw)
    if parts[0].upper() == "MATCH":
        if len(parts) < 2:
            raise ValueError(f"rules[{index}] has no MATCH target")
        return [*parts[:2]]
    if parts[0].upper() in LOGICAL_RULE_TYPES:
        if len(parts) != 3 or not parts[1].startswith("(") or not parts[1].endswith(")"):
            raise ValueError(f"rules[{index}] has malformed logical rule: {raw!r}")
        return [parts[0], parts[1], parts[2]]
    options = [part for part in parts[3:] if part in RULE_OPTIONS]
    if len(options) != len(parts[3:]):
        raise ValueError(f"rules[{index}] has unknown options: {raw!r}")
    if len(parts) < 3:
        raise ValueError(f"rules[{index}] is too short: {raw!r}")
    return [*parts[:3], *options]


def parse_rules(config: dict) -> list[list[str]]:
    rules: list[list[str]] = []
    arguments = config.get("arguments")
    for index, raw in enumerate(config["rules"], start=1):
        if not isinstance(raw, str):
            raise ValueError(f"rules[{index}] must be a string")

        match = ARGUMENT_REFERENCE.fullmatch(raw.strip())
        if match is None:
            rules.append(parse_rule_text(raw, index))
            continue

        # A whole-rule ${args.name} placeholder: every select option is a full rule,
        # so validate each candidate rule that can end up in the final configuration.
        name = match.group(1)
        spec = arguments.get(name) if isinstance(arguments, dict) else None
        if not isinstance(spec, dict) or spec.get("type") != "select":
            raise ValueError(
                f"rules[{index}] uses argument {name!r} as a whole rule but it is not a select"
            )
        options = spec.get("options")
        if not isinstance(options, list) or not options:
            raise ValueError(f"rules[{index}] argument {name!r} has no options")
        for option in options:
            value = option.get("value") if isinstance(option, dict) else None
            if not isinstance(value, str):
                raise ValueError(f"rules[{index}] argument {name!r} options must all be strings")
            rules.append(parse_rule_text(value, index))
    return rules


def check_arguments(config: dict) -> list[str]:
    """Validate the optional Stash override argument declarations."""
    errors: list[str] = []
    arguments = config.get("arguments")
    version = config.get("arguments-version")

    if arguments is None:
        if version is not None:
            errors.append("arguments-version is present but arguments is missing")
        return errors

    if version != 1:
        errors.append("arguments-version must be 1")
    if not isinstance(arguments, dict) or not arguments:
        errors.append("arguments must be a non-empty mapping")
        return errors

    for name, spec in arguments.items():
        if not isinstance(name, str) or not ARGUMENT_NAME.fullmatch(name):
            errors.append(f"argument {name!r} has an invalid name")
        if not isinstance(spec, dict):
            errors.append(f"argument {name!r} must be a mapping")
            continue

        kind = spec.get("type")
        if kind not in ARGUMENT_TYPES:
            errors.append(f"argument {name!r} has unsupported type: {kind!r}")
        if not isinstance(spec.get("title"), str) or not spec.get("title"):
            errors.append(f"argument {name!r} is missing title")

        if kind == "select":
            options = spec.get("options")
            if not isinstance(options, list) or not options:
                errors.append(f"argument {name!r} must declare a non-empty options list")
                continue
            values = []
            for option in options:
                if not isinstance(option, dict) or "value" not in option:
                    errors.append(f"argument {name!r} has an option without value")
                    continue
                values.append(option["value"])
            if len(set((type(value).__name__, repr(value)) for value in values)) != len(values):
                errors.append(f"argument {name!r} has duplicate option values")
            default = spec.get("default")
            if default is not None and default not in values:
                errors.append(f"argument {name!r} default is not one of its options")
        elif kind == "switch":
            default = spec.get("default")
            if default is not None and not isinstance(default, bool):
                errors.append(f"argument {name!r} default must be a boolean")
        elif kind == "input":
            default = spec.get("default")
            if default is not None and not isinstance(default, (str, int)):
                errors.append(f"argument {name!r} has an invalid default")

    return errors


def resolve_argument_target(target: str, arguments: object) -> tuple[list[str] | None, str | None]:
    """Resolve a full ${args.name} rule target to its select option values."""
    match = ARGUMENT_REFERENCE.fullmatch(target)
    if match is None:
        return None, None

    name = match.group(1)
    if not isinstance(arguments, dict) or name not in arguments:
        return None, f"references undeclared argument {name!r}"
    spec = arguments[name]
    if not isinstance(spec, dict):
        return None, f"argument {name!r} is not a mapping"
    if spec.get("type") != "select":
        return None, f"argument {name!r} used as a rule target must be type select"

    options = spec.get("options")
    if not isinstance(options, list) or not options:
        return None, f"argument {name!r} has no options"

    values: list[str] = []
    for option in options:
        if not isinstance(option, dict) or not isinstance(option.get("value"), str):
            return None, f"argument {name!r} options must all have string values"
        values.append(option["value"])
    return values, None


def check_dns(config: dict) -> list[str]:
    """Validate the parts of the dns section the overwrite depends on."""
    errors: list[str] = []
    dns = config.get("dns")
    if not isinstance(dns, dict):
        errors.append("dns must be a mapping")
        return errors

    nameserver = dns.get("nameserver")
    if not isinstance(nameserver, list) or not nameserver:
        errors.append("dns.nameserver must be a non-empty list")
    elif not all(isinstance(server, str) and server for server in nameserver):
        errors.append("dns.nameserver entries must be non-empty strings")

    for key in ("nameserver-policy", "hosts"):
        if key in dns and not isinstance(dns[key], dict):
            errors.append(f"dns.{key} must be a mapping")
    for key in ("fake-ip-filter", "fallback"):
        if key in dns and not isinstance(dns[key], list):
            errors.append(f"dns.{key} must be a list")

    proxy_ns = dns.get("proxy-server-nameserver")
    if "proxy-server-nameserver" in dns:
        if not isinstance(proxy_ns, list) or not proxy_ns:
            errors.append("dns.proxy-server-nameserver must be a non-empty list")
        elif not all(isinstance(server, str) and server for server in proxy_ns):
            errors.append("dns.proxy-server-nameserver entries must be non-empty strings")

    if "fallback-filter" in dns:
        ff = dns["fallback-filter"]
        if not isinstance(ff, dict):
            errors.append("dns.fallback-filter must be a mapping")
        else:
            if "geoip" in ff and not isinstance(ff["geoip"], bool):
                errors.append("dns.fallback-filter.geoip must be a boolean")
            if "geoip-code" in ff and (not isinstance(ff["geoip-code"], str) or not ff["geoip-code"]):
                errors.append("dns.fallback-filter.geoip-code must be a non-empty string")
            if "ipcidr" in ff:
                if not isinstance(ff["ipcidr"], list):
                    errors.append("dns.fallback-filter.ipcidr must be a list")
                else:
                    for cidr in ff["ipcidr"]:
                        try:
                            ipaddress.ip_network(str(cidr), strict=False)
                        except ValueError:
                            errors.append(f"dns.fallback-filter.ipcidr has invalid CIDR: {cidr!r}")

    policy = dns.get("nameserver-policy")
    if isinstance(policy, dict) and "geosite:geolocation-!cn" in policy:
        policy_keys = list(policy.keys())
        non_cn_idx = policy_keys.index("geosite:geolocation-!cn")
        for cn_key in ("geosite:cn", "geosite:category-ntp", "geosite:category-stun"):
            if cn_key in policy_keys and policy_keys.index(cn_key) > non_cn_idx:
                errors.append(
                    f"dns.nameserver-policy key {cn_key!r} must appear before 'geosite:geolocation-!cn'"
                )

    fake_ip_range = dns.get("fake-ip-range")
    if fake_ip_range is not None:
        try:
            ipaddress.ip_network(str(fake_ip_range), strict=False)
        except ValueError:
            errors.append(f"dns.fake-ip-range is not a valid CIDR: {fake_ip_range!r}")

    if "follow-rule" in dns and not isinstance(dns["follow-rule"], bool):
        errors.append("dns.follow-rule must be a boolean")

    return errors


def check_structure(config: dict) -> list[str]:
    errors: list[str] = []

    for key in ("name", "dns", "proxies", "rule-providers", "proxy-groups", "rules"):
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
    arguments = config.get("arguments")
    for index, rule in enumerate(rules, start=1):
        kind, argument, target = (rule + [""])[:3]
        if kind.upper() == "MATCH":
            target = argument
        if target not in known_targets:
            values, error = resolve_argument_target(target, arguments)
            if error is not None:
                errors.append(f"rules[{index}] {error}")
            elif values is None:
                errors.append(f"rules[{index}] references unknown target: {target!r}")
            else:
                for value in values:
                    if value not in known_targets:
                        errors.append(
                            f"rules[{index}] argument option {value!r} is not a known proxy/group"
                        )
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
    telegram_ip = first_index("RULE-SET", "rp-TelegramIP")
    cn_direct = first_index("GEOIP", "CN")
    steam_cdn = first_index("RULE-SET", "rp-SteamCDN")
    steam = first_index("GEOSITE", "steam")

    for label, before, after in (
        ("APNs rule provider before GEOIP,CN", apns_provider, cn_direct),
        ("Telegram IP rule provider before GEOIP,CN", telegram_ip, cn_direct),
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
    errors.extend(check_arguments(config))
    if "dns" in config:
        errors.extend(check_dns(config))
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
