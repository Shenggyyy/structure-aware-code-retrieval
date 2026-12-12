"""The model addresses indexed symbols only. No model input becomes a filesystem path."""

import io
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from structure_aware_retrieval.indexing import LoadedIndex, load_index
from structure_aware_retrieval.models import stable_id
from structure_aware_retrieval.relations import RelationGraph, load_graph, snapshot_sources
from structure_aware_retrieval.retrieval import BM25Retriever
from structure_aware_retrieval.workbench.comparison import _artifact
from structure_aware_retrieval.workbench.preparation import load_preparation

RESULT_BYTES = 6000


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Search(Arguments):
    query: str = Field(min_length=1, max_length=240)


class Symbol(Arguments):
    symbol_id: str = Field(pattern=r"^[a-f0-9]{64}$")


class Read(Symbol):
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)


CONTRACTS = {"search_code": Search, "read_code": Read, "related_symbols": Symbol}


def encoded(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class SnapshotTools:
    def __init__(self, index: LoadedIndex, graph: RelationGraph):
        self.searcher = BM25Retriever(index)
        self.symbols = index.symbols
        self.graph = graph
        self.snapshot = index.metadata["snapshot_id"]
        self.lines = {k: io.StringIO(v).readlines() for k, v in snapshot_sources(index).items()}

    @classmethod
    def open(cls, workspace: Path, repository_id: str, snapshot: str):
        resources = load_preparation(workspace, repository_id)
        index = load_index(_artifact(workspace, resources, "index"))
        if index.metadata["snapshot_id"] != snapshot or resources["snapshot_id"] != snapshot:
            raise ValueError("Session snapshot mismatch")
        return cls(index, load_graph(_artifact(workspace, resources, "graph"), index))

    def location(self, symbol_id: str) -> dict:
        sym = self.symbols[symbol_id]
        return dict(
            symbol_id=sym.id,
            name=sym.qualified_name,
            path=sym.path,
            start_line=sym.start_line,
            end_line=sym.end_line,
        )

    def execute(self, name: str, arguments: dict) -> dict:
        base = {"snapshot_id": self.snapshot}
        try:
            args = CONTRACTS[name].model_validate(arguments)
            if isinstance(args, Search):
                hits = self.searcher.search(args.query, top_k=9)
                rows = [self.location(h.symbol_id) | {"match_line": h.start_line} for h in hits]
            elif isinstance(args, Read):
                sym = self.symbols[args.symbol_id]
                start = args.start_line or sym.start_line
                end = args.end_line or sym.end_line
                if not sym.start_line <= start <= end <= sym.end_line:
                    raise ValueError("range_outside_symbol")
                lines = self.lines[sym.path][start - 1 : min(end, start + 39)]
                item = self.location(sym.id) | {"start_line": start, "end_line": start, "text": ""}
                for number, line in enumerate(lines, start):
                    candidate = item | {"end_line": number, "text": item["text"] + line}
                    if len(encoded(candidate).encode()) > RESULT_BYTES - 400:
                        break
                    item = candidate
                if not item["text"]:
                    raise ValueError("source_line_exceeds_limit")
                item.update(
                    id=stable_id(self.snapshot, sym.id, start, item["end_line"]),
                    truncated=item["end_line"] < end,
                )
                return base | {"ok": True, "evidence": item}
            else:
                self.location(args.symbol_id)
                rows = []
                for edge in self.graph.edges:
                    if args.symbol_id in (edge.source, edge.target):
                        outgoing = edge.source == args.symbol_id
                        rows.append(
                            self.location(edge.target if outgoing else edge.source)
                            | {
                                "kind": edge.kind,
                                "direction": "out" if outgoing else "in",
                                "confidence": edge.confidence,
                                "site": [edge.path, edge.line],
                            }
                        )
                        if len(rows) == 9:
                            break
            result = base | {"ok": True, "items": [], "limit_reached": False}
            for row in rows:
                if (
                    len(result["items"]) == 8
                    or len(encoded(result | {"items": [*result["items"], row]}).encode())
                    > RESULT_BYTES
                ):
                    result["limit_reached"] = True
                    break
                result["items"].append(row)
            return result
        except ValidationError:
            error = "invalid_arguments"
        except KeyError:
            error = "unknown_tool_or_symbol"
        except ValueError as exc:
            error = str(exc)
        return base | {"ok": False, "error": error}
