"""Every contract model follows the strict-write / lenient-read rule (section 7.2, C10, P2-1).

Models are discovered automatically, so a new contract can't skip the rules.
"""

import importlib
import pkgutil

import pytest
from pydantic import BaseModel

import findback_contracts
from findback_contracts.common import ReadModel, WriteModel
from findback_contracts.ops import HealthResponse

# Phase 1 model, kept as it is: a fixed response with a single constant field.
LEGACY_MODELS: frozenset[type[BaseModel]] = frozenset({HealthResponse})

# Contract fields that hold private data, and the only models allowed to carry them.
PRIVATE_FIELDS: dict[str, frozenset[str]] = {
    "owner_uid": frozenset(),
    "expected_details": frozenset(
        {"ItemCreateRequest", "ItemSecretUpdateRequest", "ItemSecretView", "FinderClaimView"}
    ),
    "answers": frozenset({"ClaimCreateRequest", "ClaimView", "FinderClaimView"}),
}


def _contract_models() -> list[type[BaseModel]]:
    found: dict[str, type[BaseModel]] = {}
    for info in pkgutil.iter_modules(findback_contracts.__path__, "findback_contracts."):
        module = importlib.import_module(info.name)
        for value in vars(module).values():
            if (
                isinstance(value, type)
                and issubclass(value, BaseModel)
                and value.__module__ == module.__name__
                and value not in {WriteModel, ReadModel}
            ):
                found[f"{module.__name__}.{value.__name__}"] = value
    return [found[name] for name in sorted(found)]


MODELS = _contract_models()


def test_models_were_discovered() -> None:
    assert len(MODELS) > 20


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_every_model_is_a_write_or_read_model(model: type[BaseModel]) -> None:
    assert model in LEGACY_MODELS or issubclass(model, WriteModel | ReadModel)


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_model_configuration(model: type[BaseModel]) -> None:
    config = model.model_config
    if model in LEGACY_MODELS:
        return
    assert config.get("frozen") is True
    assert config.get("validate_by_name") is True
    assert config.get("serialize_by_alias") is True
    assert config.get("alias_generator") is not None
    if issubclass(model, WriteModel):
        assert config.get("extra") == "forbid"
        assert config.get("str_strip_whitespace") is True
    else:
        assert config.get("extra") == "ignore"


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_json_field_names_are_camel_case(model: type[BaseModel]) -> None:
    for name, field in model.model_fields.items():
        alias = field.alias or name
        assert "_" not in alias, f"{model.__name__}.{name} -> {alias}"


@pytest.mark.parametrize("field_name", sorted(PRIVATE_FIELDS))
def test_private_fields_appear_only_where_allowed(field_name: str) -> None:
    carrying = {m.__name__ for m in MODELS if field_name in m.model_fields}
    assert carrying == PRIVATE_FIELDS[field_name]
