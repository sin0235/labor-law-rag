"""Kiểm tra bao snapshot tách biệt với bước materialize graph.

Hàm chỉ kiểm tra metadata đã cung cấp, không chứng nhận sự thật nguồn hay tạo edge.
Ngữ nghĩa endpoint được kiểm tra riêng trong graph.validate_endpoint_links.
"""

from datetime import date


class SnapshotValidationError(ValueError):
    pass


NODE_TYPES = {
    "SOURCE_ARTIFACT",
    "DOCUMENT",
    "PROVISION_IDENTITY",
    "PROVISION_VERSION",
    "LEGISLATIVE_ACTION",
}
STATUSES = {"CANDIDATE", "VERIFIED", "REJECTED", "UNKNOWN", "CONFLICT"}
CONTENT_STRUCTURAL_STATUS = "SOURCE_BOUND_STRUCTURAL"


def validate_graph(
    nodes: list[dict],
    edges: list[dict],
    snapshot_id: str,
    *,
    graph_role: str = "NORMATIVE",
) -> None:
    def require(condition: bool, detail: str) -> None:
        if not condition:
            raise SnapshotValidationError(detail)

    def identifier(value: object) -> bool:
        return isinstance(value, str) and bool(value.strip())

    require(isinstance(nodes, list) and isinstance(edges, list), "nodes/edges must be lists")
    seen_nodes = set()
    for node in nodes:
        require(isinstance(node, dict), "node must be an object")
        require(
            identifier(node.get("entity_type")) and node["entity_type"] in NODE_TYPES,
            "invalid node type",
        )
        require(identifier(node.get("entity_id")), "invalid node ID")
        key = (node["entity_type"], node["entity_id"])
        require(key not in seen_nodes, "duplicate node")
        seen_nodes.add(key)
        require(node.get("snapshot_id") == snapshot_id, "node snapshot mismatch")
    seen_edges = set()
    for edge in edges:
        require(isinstance(edge, dict), "edge must be an object")
        for field in (
            "edge_id",
            "edge_type",
            "source_entity_type",
            "source_entity_id",
            "target_entity_type",
            "target_entity_id",
        ):
            require(identifier(edge.get(field)), f"invalid {field}")
        require(edge["edge_id"] not in seen_edges, "duplicate edge")
        seen_edges.add(edge["edge_id"])
        require(edge.get("snapshot_id") == snapshot_id, "edge snapshot mismatch")
        edge_status = edge.get("verification_status")
        structural = edge.get("edge_type") in {"CONTAINS", "STRUCTURAL_PARENT", "HAS_VERSION"}
        require(
            isinstance(edge_status, str)
            and (
                edge_status in STATUSES
                or (
                    graph_role == "CONTENT_QUERY_SCOPED"
                    and structural
                    and edge_status == CONTENT_STRUCTURAL_STATUS
                )
            ),
            "invalid verification status",
        )
        if graph_role == "CONTENT_QUERY_SCOPED" and structural:
            require(
                edge_status == CONTENT_STRUCTURAL_STATUS
                and edge.get("verification_basis")
                in {"SOURCE_BOUND_STRUCTURE", "VERIFIED_ADDITION_ACTION"},
                "content structural edge lacks source-bound basis",
            )
        require(type(edge.get("normative_graph_eligible")) is bool, "invalid eligibility")
        if edge["normative_graph_eligible"]:
            require(graph_role == "NORMATIVE", "content graph cannot declare normative eligibility")
            require(edge_status == "VERIFIED", "normative edge must be VERIFIED")
            if not structural and edge["edge_type"] != "ASSERTED_BY":
                start, end = edge.get("source_span_start"), edge.get("source_span_end")
                require(
                    type(start) is int and type(end) is int and 0 <= start < end,
                    "normative relation/action lacks source span",
                )
        require(
            edge.get("source_version_binding_status") in ("BOUND", "UNRESOLVED", "NOT_APPLICABLE"),
            "invalid binding state",
        )
        require(
            edge.get("start_bound_state") in ("KNOWN", "UNKNOWN", "CONFLICT", "NOT_APPLICABLE"),
            "invalid start state",
        )
        require(
            edge.get("end_bound_state")
            in ("KNOWN", "OPEN_ENDED_VERIFIED", "UNKNOWN", "CONFLICT", "NOT_APPLICABLE"),
            "invalid end state",
        )
        for prefix in ("source_", "target_"):
            require(
                (edge[prefix + "entity_type"], edge[prefix + "entity_id"]) in seen_nodes,
                "missing endpoint",
            )
        for field in ("valid_from", "valid_to"):
            if edge.get(field) is not None:
                require(isinstance(edge[field], str), "invalid date")
                try:
                    date.fromisoformat(edge[field])
                except ValueError as exc:
                    raise SnapshotValidationError("invalid date") from exc
        if edge.get("valid_from") and edge.get("valid_to"):
            require(
                date.fromisoformat(edge["valid_from"]) < date.fromisoformat(edge["valid_to"]),
                "empty/reversed interval",
            )
        if any(edge.get(field) is not None for field in ("source_span_start", "source_span_end")):
            start, end = edge.get("source_span_start"), edge.get("source_span_end")
            require(
                type(start) is int and type(end) is int and 0 <= start < end, "invalid source span"
            )
