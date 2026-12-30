"""Unit tests for the YAML prompt loader and config routing."""

from newsletter.config import find_project_root
from newsletter.llm.prompts import get_active_prompt, get_active_versions
from newsletter.llm.router import ModelRouter


def test_prompt_loader_reads_registry_and_rank_v1() -> None:
    prompts_dir = find_project_root() / "prompts"
    spec = get_active_prompt("rank", prompts_dir=prompts_dir)
    assert spec.id == "rank"
    assert spec.version == "v1"
    assert spec.output_schema == "RankBatchOutput"
    versions = get_active_versions(prompts_dir=prompts_dir)
    assert versions["rank"] == "v1"


def test_model_router_loads_project_config() -> None:
    config_dir = find_project_root() / "config"
    router = ModelRouter.from_yaml(config_dir=config_dir)
    assert router.get("ranker").model
    assert router.get("judge").model != router.get("writer").model
    assert router.get("illustrator").enabled is False
