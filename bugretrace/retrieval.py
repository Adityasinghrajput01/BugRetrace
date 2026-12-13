"""Line-based requirement chunks, semantic vectors and project-scoped search."""

import json
import urllib.request

from qdrant_client import QdrantClient, models


def chunks(text):
    result = []
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if len(line) > 600 or len(result) >= 200:
            raise ValueError("Use up to 200 rules of at most 600 characters each.")
        result.append((i, line))
    if not result:
        raise ValueError("No requirement lines found")
    return result


def embed(url, texts):
    data = json.dumps(
        dict(model="all-minilm", input=texts, truncate=False, keep_alive=0)
    ).encode()
    req = urllib.request.Request(
        url + "/api/embed", data, {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=120) as response:
        return json.load(response)["embeddings"]


class Index:
    def __init__(self, size):
        self.db = QdrantClient(":memory:")
        self.db.create_collection(
            "rules",
            vectors_config=models.VectorParams(
                size=size, distance=models.Distance.COSINE
            ),
        )

    def add(self, project, rows, vectors):
        from uuid import NAMESPACE_URL, uuid5

        self.db.upsert(
            "rules",
            points=[
                models.PointStruct(
                    id=str(uuid5(NAMESPACE_URL, f"{project}/{line}")),
                    vector=vector,
                    payload=dict(project=project, line=line, text=text),
                )
                for (line, text), vector in zip(rows, vectors, strict=True)
            ],
        )

    def search(self, project, vector, k):
        scope = models.Filter(
            must=[
                models.FieldCondition(
                    key="project", match=models.MatchValue(value=project)
                )
            ]
        )
        points = self.db.query_points(
            "rules", query=vector, query_filter=scope, limit=k
        ).points
        return [
            dict(
                line=p.payload["line"], text=p.payload["text"], score=round(p.score, 5)
            )
            for p in points
        ]

    def close(self):
        self.db.close()
