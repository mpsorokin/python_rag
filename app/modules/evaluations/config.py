from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.config import Settings
from app.modules.workspaces.schemas import WorkspaceSettings
from app.providers.embeddings.providers import (
    FakeEmbeddingProvider,
    LocalQwenProvider,
    OpenAIEmbeddingProvider,
    VoyageEmbeddingProvider,
)
from app.providers.llm.factory import load_models
from app.rag.chunking.base import ChunkStrategy
from app.rag.evaluation import EvalQuestion
from app.rag.pipeline import ANSWER_PROMPT, ANSWER_PROMPT_RU, SINGLE_DOCUMENT_PROMPT_RU
from app.rag.reranking import RERANK_PROMPT
from app.rag.rewriting import REWRITE_PROMPT

VERSION = "v1"
DATASET = Path(__file__).resolve().parents[3] / "datasets" / "eval" / VERSION
JUDGE_PROMPT = "judge-v1"
SEED = 20270102


class Question(EvalQuestion):
    split: Literal["dev", "test"]
    category: Literal[
        "factual", "multi_document", "technical", "ambiguous", "unanswerable", "prompt_injection"
    ]

    @model_validator(mode="after")
    def check_labels(self) -> Self:
        if self.answerable != bool(self.expected_answer) or self.answerable != bool(self.evidence):
            raise ValueError("Answer and evidence must agree")
        return self


class Experiment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    suite: Literal["smoke", "dev", "sweep", "keyword", "keyword-smoke", "keyword-dev", "test"]
    budget_usd: Decimal = Field(gt=0, le=100, decimal_places=8)

    @property
    def repetitions(self) -> int:
        return 3 if self.suite == "test" else 1

    def questions(self) -> list[Question]:
        split = "test" if self.suite == "test" else "dev"
        lines = (DATASET / "questions.jsonl").read_text(encoding="utf-8").splitlines()
        items = [q for line in lines if (q := Question.model_validate_json(line)).split == split]
        if self.suite in ("smoke", "keyword-smoke"):
            return [
                next(q for q in items if q.category == c)
                for c in (
                    "factual",
                    "technical",
                    "multi_document",
                    "unanswerable",
                    "prompt_injection",
                )
            ]
        return items

    def variants(self) -> dict[str, WorkspaceSettings]:
        if self.suite in ("keyword-smoke", "keyword-dev"):
            return {"keyword": WorkspaceSettings(search_mode="keyword", reranking_enabled=False)}
        if self.suite in ("keyword", "sweep"):
            # Change one setting relative to the sliding 512/64 reference.
            base = WorkspaceSettings(
                search_mode="keyword" if self.suite == "keyword" else "hybrid",
                reranking_enabled=False,
                chunk_strategy=ChunkStrategy.SLIDING,
            )
            changes: dict[str, dict[str, Any]] = {
                "reference": {},
                "top5": {"retrieval_top_k": 5},
                "top10": {"retrieval_top_k": 10},
                "size256": {"chunk_size": 256},
                "size1024": {"chunk_size": 1024},
                "overlap0": {"chunk_overlap": 0},
                "overlap128": {"chunk_overlap": 128},
                "fixed": {"chunk_strategy": "fixed"},
                "structure": {"chunk_strategy": "structure"},
            }
            return {
                k: WorkspaceSettings.model_validate(base.model_dump() | v)
                for k, v in changes.items()
            }
        return {
            key: WorkspaceSettings(
                search_mode="vector" if key == "A" else "hybrid",
                reranking_enabled=key in "CD",
                query_rewriting_enabled=key == "D",
            )
            for key in ("D" if self.suite == "smoke" else "ABCD")
        }


def digest(root: Path, paths: list[Path]) -> str:
    h = sha256()
    for path in sorted(paths):
        h.update(path.relative_to(root).as_posix().encode() + b"\0")
        h.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def snapshot(exp: Experiment, settings: Settings) -> dict[str, Any]:
    root = Path(__file__).resolve().parents[2]
    models = load_models()
    offline = exp.suite == "keyword"
    params = (
        {}
        if offline
        else settings.model_dump(
            mode="json",
            include={
                "embedding_provider",
                "embedding_timeout_seconds",
                "embedding_batch_tokens",
                "llm_answer_model",
                "llm_utility_model",
                "llm_timeout_seconds",
                "llm_answer_effort",
                "llm_utility_effort",
                "token_budget",
                "rewrite_timeout_seconds",
                "rerank_timeout_seconds",
            },
        )
    )
    if not offline:
        params["models"] = [
            models[n].model_dump(mode="json")
            for n in (settings.llm_answer_model, settings.llm_utility_model)
        ]
        params["endpoint_sha256"] = sha256(
            "\n".join(
                (
                    settings.minimax_anthropic_base_url,
                    settings.minimax_openai_base_url,
                    settings.openai_base_url,
                )
            ).encode()
        ).hexdigest()
    providers: dict[
        str,
        type[
            FakeEmbeddingProvider
            | OpenAIEmbeddingProvider
            | VoyageEmbeddingProvider
            | LocalQwenProvider
        ],
    ] = {
        "fake": FakeEmbeddingProvider,
        "local": LocalQwenProvider,
        "openai": OpenAIEmbeddingProvider,
        "voyage": VoyageEmbeddingProvider,
    }
    if exp.suite.startswith("keyword"):
        params.pop("embedding_provider", None)
    embedding = providers[
        "fake" if exp.suite.startswith("keyword") else settings.embedding_provider
    ]
    params["embedding_model"] = embedding.model_name
    params["embedding_usd_per_million"] = str(embedding.usd_per_million)
    return {
        "experiment": exp.model_dump(mode="json"),
        "parameters": params,
        "variants": {k: v.model_dump(mode="json") for k, v in exp.variants().items()},
        "dataset_sha256": digest(
            DATASET, [DATASET / "questions.jsonl", *DATASET.glob("corpus/*.md")]
        ),
        "code_sha256": digest(root, [*root.rglob("*.py"), *root.glob("rag/prompts/*.md")]),
        "prompts": [
            ANSWER_PROMPT,
            ANSWER_PROMPT_RU,
            SINGLE_DOCUMENT_PROMPT_RU,
            REWRITE_PROMPT,
            RERANK_PROMPT,
            JUDGE_PROMPT,
        ],
        "seed": SEED,
        "repetitions": exp.repetitions,
        "questions": [q.id for q in exp.questions()],
        "concurrency": 1,
        "rpm": settings.minimax_rpm,
        "cache": False,
        "fallback": False,
    }


def revision(settings: Settings) -> str:
    if settings.git_commit:
        return settings.git_commit
    git = DATASET.parents[2] / ".git"
    head = git / "HEAD"
    if head.is_file():
        value = head.read_text().strip()
        if not value.startswith("ref: "):
            return value
        ref = git / value[5:]
        if ref.is_file():
            return ref.read_text().strip()
    return "unknown"
