"""
Relationship Engine — extract directed edges between Azure resources.

Two complementary sources of relationships:

1. **Structural** — every Azure ``resource_id`` already encodes hierarchy:
       /subscriptions/{sid}/resourceGroups/{rg}/providers/Microsoft.{ns}/{type}/{name}
   yielding:
       Subscription --CONTAINS--> ResourceGroup --CONTAINS--> Resource

2. **Referential** — embedded inside each resource's ``raw_properties`` JSON
   (already stored in ``resource_inventory.raw_properties`` by Phase 1):

       VirtualMachine.networkProfile.networkInterfaces[*].id     → NIC
       NIC.ipConfigurations[*].publicIPAddress.id                → PublicIPAddress
       NIC.ipConfigurations[*].subnet.id                         → VirtualNetwork/Subnet
       NIC.networkSecurityGroup.id                               → NSG
       VirtualMachine.storageProfile.osDisk.managedDisk.id       → Disk
       VirtualMachine.storageProfile.dataDisks[*].managedDisk.id → Disk
       AppService.serverFarmId                                   → AppServicePlan
       SqlDatabase server (parent id chain)                      → SqlServer
       PrivateEndpoint.privateLinkServiceConnections[*].privateLinkServiceId
                                                                 → Target resource

3. **Operational** — cross-table links derived from related DB rows:
       Resource <-- HAS_COST -- CostRecord
       Resource <-- HAS_RECOMMENDATION -- AdvisorRecommendation
       Resource <-- HAS_METRIC -- MetricRow   (skipped — high cardinality)

Output is a list of :class:`ResourceEdge` dataclasses ready for SQL persistence
and (optionally) for embedding into Qdrant payloads as a `related_resources`
array for graph-aware retrieval.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable


# ── Public dataclasses ───────────────────────────────────────────────────────

@dataclass(frozen=True)
class ResourceNode:
    """Identity of one resource in the graph."""
    resource_id: str
    name: str
    resource_type: str          # microsoft.<ns>/<type>
    subscription_id: str
    resource_group: str

    @property
    def short_type(self) -> str:
        return self.resource_type.split("/")[-1] if self.resource_type else ""


@dataclass(frozen=True)
class ResourceEdge:
    """
    A directed edge: source --rel_type--> target.

    rel_type vocabulary (controlled):
        CONTAINS, USES_NIC, HAS_PUBLIC_IP, IN_SUBNET, PROTECTED_BY_NSG,
        HAS_DISK, HOSTED_ON_PLAN, IN_SQL_SERVER, PRIVATE_LINK_TO,
        HAS_COST, HAS_RECOMMENDATION
    """
    source_id: str
    source_type: str
    target_id: str
    target_type: str
    rel_type: str
    scan_id: str | None = None
    properties: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id":   self.source_id,
            "source_type": self.source_type,
            "target_id":   self.target_id,
            "target_type": self.target_type,
            "rel_type":    self.rel_type,
            "scan_id":     self.scan_id,
            "properties":  dict(self.properties),
        }


# ── Resource ID parsing ──────────────────────────────────────────────────────

_RESOURCE_ID_RE = re.compile(
    r"^/subscriptions/(?P<sub>[^/]+)"
    r"(?:/resourceGroups/(?P<rg>[^/]+))?"
    r"(?:/providers/(?P<provider>[^/]+)/(?P<rest>.+))?$",
    re.IGNORECASE,
)


def parse_resource_id(rid: str) -> dict[str, str] | None:
    """Return {sub, rg, provider, rest, type} from a full Azure resource ID, or None."""
    if not rid or not isinstance(rid, str):
        return None
    m = _RESOURCE_ID_RE.match(rid.strip())
    if not m:
        return None
    rest = (m.group("rest") or "").strip("/")
    provider = (m.group("provider") or "").lower()
    # Type follows the pattern <providerType>[/<subType>]/<name>[/<subType>/<name>...]
    rtype = ""
    if rest:
        parts = rest.split("/")
        # Take alternating segments (type/name/type/name/...): types are even-indexed
        type_parts = [p for i, p in enumerate(parts) if i % 2 == 0]
        rtype = f"{provider}/{'/'.join(type_parts)}".lower()
    return {
        "subscription_id": (m.group("sub") or "").lower(),
        "resource_group":  (m.group("rg") or "").lower(),
        "provider":        provider,
        "type":            rtype,
        "rest":            rest,
    }


def subscription_id_of(rid: str) -> str:
    info = parse_resource_id(rid)
    return info["subscription_id"] if info else ""


def short_type(rid: str) -> str:
    info = parse_resource_id(rid)
    return info["type"] if info else ""


# ── Extractor ────────────────────────────────────────────────────────────────

class RelationshipExtractor:
    """
    Walks a resource_inventory row (with its ``raw_properties`` JSON) and emits
    every edge it can identify. Pure function — no I/O, no DB.
    """

    def extract_for_resource(
        self,
        resource: dict[str, Any],
        *,
        scan_id: str | None = None,
    ) -> list[ResourceEdge]:
        """
        Parameters
        ----------
        resource : dict
            A `resource_inventory` row as a dict with at least keys:
            resource_id, resource_type, name, subscription_id, resource_group,
            and optionally raw_properties (dict or JSON string).
        scan_id : str | None
            Versioning tag — propagated to every edge.
        """
        edges: list[ResourceEdge] = []
        rid = (resource.get("resource_id") or "").strip()
        rtype = (resource.get("resource_type") or "").lower()
        if not rid:
            return edges

        # 1. Structural edges from the resource_id itself
        info = parse_resource_id(rid)
        if info:
            sub = info["subscription_id"]
            rg = info["resource_group"]
            if sub:
                sub_id = f"/subscriptions/{sub}"
                if rg:
                    rg_id = f"/subscriptions/{sub}/resourceGroups/{rg}"
                    edges.append(ResourceEdge(
                        source_id=sub_id,
                        source_type="microsoft.resources/subscriptions",
                        target_id=rg_id,
                        target_type="microsoft.resources/subscriptions/resourcegroups",
                        rel_type="CONTAINS",
                        scan_id=scan_id,
                    ))
                    edges.append(ResourceEdge(
                        source_id=rg_id,
                        source_type="microsoft.resources/subscriptions/resourcegroups",
                        target_id=rid,
                        target_type=rtype,
                        rel_type="CONTAINS",
                        scan_id=scan_id,
                    ))

        # 2. Referential edges from raw_properties
        props = self._props_dict(resource)
        if props:
            edges.extend(self._referential_edges(rid, rtype, props, scan_id))

        return edges

    def extract_many(
        self,
        resources: Iterable[dict[str, Any]],
        *,
        scan_id: str | None = None,
    ) -> list[ResourceEdge]:
        """Run extraction across a list, deduping identical edges."""
        seen: set[tuple[str, str, str]] = set()
        out: list[ResourceEdge] = []
        for r in resources:
            for e in self.extract_for_resource(r, scan_id=scan_id):
                key = (e.source_id.lower(), e.rel_type, e.target_id.lower())
                if key in seen:
                    continue
                seen.add(key)
                out.append(e)
        return out

    # ── helpers ──────────────────────────────────────────────────────────────

    def _props_dict(self, resource: dict[str, Any]) -> dict[str, Any]:
        raw = resource.get("raw_properties") or resource.get("properties") or {}
        if isinstance(raw, str):
            try:
                import json
                raw = json.loads(raw)
            except Exception:
                return {}
        return raw if isinstance(raw, dict) else {}

    def _referential_edges(
        self,
        source_id: str,
        source_type: str,
        props: dict[str, Any],
        scan_id: str | None,
    ) -> list[ResourceEdge]:
        edges: list[ResourceEdge] = []

        def add(target_id: Any, target_type: str, rel_type: str, **extra):
            if not isinstance(target_id, str) or not target_id.startswith("/subscriptions/"):
                return
            edges.append(ResourceEdge(
                source_id=source_id,
                source_type=source_type,
                target_id=target_id,
                target_type=target_type or short_type(target_id),
                rel_type=rel_type,
                scan_id=scan_id,
                properties=extra,
            ))

        # ── microsoft.compute/virtualmachines ────────────────────────────────
        if "virtualmachines" in source_type:
            np = (props.get("networkProfile") or {})
            for nic in np.get("networkInterfaces", []) or []:
                add(nic.get("id"), "microsoft.network/networkinterfaces", "USES_NIC")
            sp = (props.get("storageProfile") or {})
            os_disk = (sp.get("osDisk") or {}).get("managedDisk") or {}
            add(os_disk.get("id"), "microsoft.compute/disks", "HAS_DISK", disk_role="os")
            for d in sp.get("dataDisks", []) or []:
                md = (d.get("managedDisk") or {})
                add(md.get("id"), "microsoft.compute/disks", "HAS_DISK", disk_role="data")

        # ── microsoft.network/networkinterfaces ──────────────────────────────
        if "networkinterfaces" in source_type:
            for ipc in props.get("ipConfigurations", []) or []:
                ip_props = (ipc.get("properties") or ipc)
                pip = (ip_props.get("publicIPAddress") or {})
                add(pip.get("id"), "microsoft.network/publicipaddresses", "HAS_PUBLIC_IP")
                subnet = (ip_props.get("subnet") or {})
                add(subnet.get("id"), "microsoft.network/virtualnetworks/subnets", "IN_SUBNET")
            nsg = (props.get("networkSecurityGroup") or {})
            add(nsg.get("id"), "microsoft.network/networksecuritygroups", "PROTECTED_BY_NSG")

        # ── microsoft.web/sites ──────────────────────────────────────────────
        if source_type.startswith("microsoft.web/sites"):
            plan = props.get("serverFarmId")
            add(plan, "microsoft.web/serverfarms", "HOSTED_ON_PLAN")

        # ── microsoft.sql/servers/databases ──────────────────────────────────
        if "sql/servers/databases" in source_type:
            # SQL DB parent is the SQL server — derived from its own id chain
            # /subscriptions/x/resourceGroups/y/providers/Microsoft.Sql/servers/SRV/databases/DB
            parent = source_id.rsplit("/databases/", 1)[0] if "/databases/" in source_id else None
            add(parent, "microsoft.sql/servers", "IN_SQL_SERVER")

        # ── microsoft.network/privateendpoints ───────────────────────────────
        if "privateendpoints" in source_type:
            for plsc in props.get("privateLinkServiceConnections", []) or []:
                tgt = (plsc.get("privateLinkServiceId")
                       or plsc.get("properties", {}).get("privateLinkServiceId"))
                add(tgt, short_type(tgt or ""), "PRIVATE_LINK_TO")

        return edges


# ── Operational edges (cost + advisor) ───────────────────────────────────────

def cost_edges(
    cost_rows: Iterable[dict[str, Any]],
    *,
    scan_id: str | None = None,
) -> list[ResourceEdge]:
    """One edge per (resource → cost-record). The cost record itself is virtual."""
    out: list[ResourceEdge] = []
    seen: set[str] = set()
    for c in cost_rows:
        rid = (c.get("resource_id") or "").strip()
        if not rid or rid in seen:
            continue
        seen.add(rid)
        out.append(ResourceEdge(
            source_id=rid,
            source_type=short_type(rid),
            target_id=f"{rid}#cost",
            target_type="virtual/cost-rollup",
            rel_type="HAS_COST",
            scan_id=scan_id,
        ))
    return out


def advisor_edges(
    advisor_rows: Iterable[dict[str, Any]],
    *,
    scan_id: str | None = None,
) -> list[ResourceEdge]:
    """One edge per (resource → advisor-recommendation)."""
    out: list[ResourceEdge] = []
    for a in advisor_rows:
        rid = (a.get("resource_id") or "").strip()
        rec_id = (a.get("recommendation_id") or "").strip()
        if not rid or not rec_id:
            continue
        out.append(ResourceEdge(
            source_id=rid,
            source_type=short_type(rid),
            target_id=rec_id,
            target_type="microsoft.advisor/recommendations",
            rel_type="HAS_RECOMMENDATION",
            scan_id=scan_id,
            properties={
                "impact":    a.get("impact"),
                "category":  a.get("category"),
            },
        ))
    return out
