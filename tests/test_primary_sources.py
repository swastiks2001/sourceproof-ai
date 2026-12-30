"""Unit tests for primary-source detection and artifact classification."""

from newsletter.enrich.primary_sources import (
    classify_artifact_kind,
    discover_primary_artifacts,
    is_primary_source,
    parse_github_repo,
    parse_hf_model_id,
)

DOMAINS = ["arxiv.org", "github.com", "huggingface.co", "openai.com", "anthropic.com"]


def test_is_primary_source() -> None:
    assert is_primary_source("https://arxiv.org/abs/2501.00001", DOMAINS)
    assert is_primary_source("https://www.github.com/org/repo", DOMAINS)
    assert not is_primary_source("https://random-blog.example.com/post", DOMAINS)


def test_classify_artifact_kind() -> None:
    assert classify_artifact_kind("https://arxiv.org/abs/2501.00001") == "paper"
    assert classify_artifact_kind("https://github.com/vllm-project/vllm") == "repo"
    assert classify_artifact_kind("https://huggingface.co/meta-llama/Llama-3") == "model"
    assert classify_artifact_kind("https://huggingface.co/datasets/openai/gsm8k") == "dataset"
    assert classify_artifact_kind("https://huggingface.co/spaces/org/demo") == "demo"
    assert classify_artifact_kind("https://openai.com/api/pricing") == "pricing"


def test_discover_primary_artifacts() -> None:
    found = discover_primary_artifacts(
        "https://techcrunch.com/some-ai-article",
        [
            "https://arxiv.org/abs/2501.00001",
            "https://github.com/org/cool-repo",
            "https://twitter.com/somebody",
        ],
        DOMAINS,
    )
    assert found == [
        ("paper", "https://arxiv.org/abs/2501.00001"),
        ("repo", "https://github.com/org/cool-repo"),
    ]


def test_parse_github_and_hf_ids() -> None:
    assert parse_github_repo("https://github.com/openai/whisper.git") == ("openai", "whisper")
    assert parse_github_repo("https://github.com/topics/llm") is None
    assert parse_hf_model_id("https://huggingface.co/google/gemma-3-4b") == "google/gemma-3-4b"
    assert parse_hf_model_id("https://huggingface.co/datasets/foo/bar") is None
