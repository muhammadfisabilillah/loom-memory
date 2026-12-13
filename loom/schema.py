"""Graph schema: constraints and indexes for the Loom store."""

from __future__ import annotations

from .embed import active_dim


def statements(dim: int | None = None) -> list[str]:
    """Schema statements; vector indexes sized to the active embedder."""
    dim = int(dim or active_dim())
    index = (
        "CREATE VECTOR INDEX {name} IF NOT EXISTS FOR (m:{label}) ON (m.embedding) "
        "OPTIONS {{indexConfig: {{`vector.dimensions`: {dim}, `vector.similarity_function`: 'cosine'}}}}"
    )
    return [
        "CREATE CONSTRAINT project_name IF NOT EXISTS FOR (p:Project) REQUIRE p.name IS UNIQUE",
        "CREATE CONSTRAINT file_id IF NOT EXISTS FOR (f:File) REQUIRE f.id IS UNIQUE",
        "CREATE CONSTRAINT symbol_id IF NOT EXISTS FOR (s:Symbol) REQUIRE s.id IS UNIQUE",
        "CREATE CONSTRAINT note_id IF NOT EXISTS FOR (n:Note) REQUIRE n.id IS UNIQUE",
        "CREATE CONSTRAINT memory_id IF NOT EXISTS FOR (m:Memory) REQUIRE m.id IS UNIQUE",
        "CREATE CONSTRAINT topic_name IF NOT EXISTS FOR (t:Topic) REQUIRE t.name IS UNIQUE",
        "CREATE CONSTRAINT package_name IF NOT EXISTS FOR (k:Package) REQUIRE k.name IS UNIQUE",
        "CREATE CONSTRAINT route_id IF NOT EXISTS FOR (r:Route) REQUIRE r.id IS UNIQUE",
        index.format(name="memory_embedding", label="Memory", dim=dim),
        index.format(name="symbol_embedding", label="Symbol", dim=dim),
        index.format(name="note_embedding", label="Note", dim=dim),
    ]


STATEMENTS = statements()


def ensure_schema(db, dim: int | None = None) -> None:
    """Apply the schema, tolerating statements that already exist."""
    for statement in statements(dim):
        try:
            db.execute(statement)
        except Exception as exc:  # already exists / unsupported on this version
            if "already exists" not in str(exc).lower():
                raise
