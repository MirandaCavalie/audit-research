"""The identity ladder: network / member firm / office / individual.

Only the member firm and the individual are AuditProviders. The network is a
branding label; the office is an attribute of the engagement, never a provider.
The member firm's identity anchor is its PCAOB Firm ID, not its name.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from firm_scout.records import ProviderNetwork


class NetworkRegistry:
    """Maps a member firm to a network label only on an exact double match.

    Inferring the network from the name ("contains 'Deloitte'") is exactly the
    heuristic that merges a global network with its member firms, so a mapping
    applies only when BOTH the PCAOB firm id and the normalized legal name
    match the curated entry. Otherwise the network stays unknown.
    """

    def __init__(self, path: Path):
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.version = str(payload["version"])
        self.networks = {
            item["network_id"]: ProviderNetwork(
                network_id=item["network_id"], display_name=item["display_name"]
            )
            for item in payload.get("networks", [])
        }
        self.members = {
            (str(item["pcaob_firm_id"]), normalize_firm_name(item["legal_name"])): item[
                "network_id"
            ]
            for item in payload.get("member_firms", [])
        }

    def network_for(self, pcaob_firm_id: str | None, legal_name: str) -> str | None:
        if not pcaob_firm_id:
            return None
        return self.members.get((str(pcaob_firm_id), normalize_firm_name(legal_name)))

    def network(self, network_id: str) -> ProviderNetwork | None:
        return self.networks.get(network_id)


def normalize_firm_name(name: str) -> str:
    collapsed = re.sub(r"\s+", " ", name).strip().casefold()
    return collapsed.replace(".", "").replace(",", "")


def member_firm_provider_id(pcaob_firm_id: str | None, legal_name: str) -> str:
    """Identity is the PCAOB Firm ID when present; a slug of the name otherwise."""
    if pcaob_firm_id:
        return f"ap-pcaob-{pcaob_firm_id}"
    slug = re.sub(r"[^a-z0-9]+", "-", normalize_firm_name(legal_name)).strip("-")
    return f"ap-unregistered-{slug}"
