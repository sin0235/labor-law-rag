<<<<<<< Updated upstream
"""Truy xuất, lọc theo thời gian và xếp hạng lại."""
=======
"""Truy xuất, lọc theo thời gian và xếp hạng lại.

Load optional retrievers on demand so graph/evidence can run without BM25 or
dense-index dependencies.
"""

from importlib import import_module

__all__ = [
    "BM25RetrievalError",
    "BM25Retriever",
    "DenseRetrievalError",
    "DenseRetriever",
    "ExactReferenceError",
    "collapse_b0_window_hits",
    "retrieve_exact_reference_seeds",
    "weighted_rrf",
]

_EXPORT_MODULES = {
    "weighted_rrf": "_ranking",
    "collapse_b0_window_hits": "b0",
    "BM25RetrievalError": "bm25",
    "BM25Retriever": "bm25",
    "DenseRetrievalError": "dense",
    "DenseRetriever": "dense",
    "ExactReferenceError": "exact_reference",
    "retrieve_exact_reference_seeds": "exact_reference",
}


def __getattr__(name: str):
    module = _EXPORT_MODULES.get(name)
    if module is None:
        raise AttributeError(name)
    value = getattr(import_module(f".{module}", __name__), name)
    globals()[name] = value
    return value
>>>>>>> Stashed changes
