from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel, ReviewLabel

__all__ = ["IncorrectCause", "PrimaryLabel", "ReviewLabel", "ReviewStore"]


def __getattr__(name: str) -> object:
    """Keep the local store API without loading edge-only dependencies for Lambda."""

    if name == "ReviewStore":
        from warehouse_vpc.review.store import ReviewStore

        return ReviewStore
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
