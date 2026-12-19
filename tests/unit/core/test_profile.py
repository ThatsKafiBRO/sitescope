from pathlib import Path
from typing import Any

import pytest
import yaml

from sitescope.core.profile import DEFAULT_PROFILE, RULE_IDS, Profile, load_profile


def _default_data() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(DEFAULT_PROFILE.read_text(encoding="utf-8"))
    return data


def test_default_profile_is_valid_and_covers_the_24_rules() -> None:
    profile = load_profile()

    assert set(profile.rules) == RULE_IDS
    assert len(profile.rules) == 24
    assert sum(rule.weight for rule in profile.rules.values()) == 100
    assert profile.categories == {"A": 20, "B": 20, "C": 20, "D": 20, "E": 20}


def test_default_profile_carries_catalogue_weights_and_thresholds() -> None:
    profile = load_profile()

    assert profile.rules["B2"].weight == 6
    assert profile.rules["E1"].weight == 7
    assert profile.rules["C1"].params == {"lcp_full_ms": 2500, "lcp_zero_ms": 4000}
    assert profile.rules["B1"].params["title_max"] == 60


def test_ai_rules_weigh_15_points_in_the_default_profile() -> None:
    rules = load_profile().rules

    assert sum(rules[rule_id].weight for rule_id in ("E1", "E2", "E4")) == 15


def test_params_are_keyed_by_rule_id() -> None:
    profile = load_profile()

    assert profile.params["A1"] == {"full_ratio": 1.0, "zero_ratio": 0.5}
    assert profile.params["A4"] == {}


def test_profile_whose_weights_sum_to_99_is_rejected_with_a_clear_error() -> None:
    data = _default_data()
    data["rules"]["A1"]["weight"] = 4

    with pytest.raises(ValueError, match="rule weights sum to 99, expected 100"):
        Profile.model_validate(data)


def test_profile_whose_category_total_is_off_is_rejected() -> None:
    data = _default_data()
    data["rules"]["A1"]["weight"] = 4  # A: 19
    data["rules"]["E5"]["weight"] = 3  # E: 21, total still 100

    with pytest.raises(ValueError, match="category A rule weights sum to 19"):
        Profile.model_validate(data)


def test_profile_with_an_unknown_rule_id_is_rejected() -> None:
    data = _default_data()
    data["rules"]["Z9"] = {"weight": 0}

    with pytest.raises(ValueError, match="unknown rule id.*Z9"):
        Profile.model_validate(data)


def test_profile_missing_a_category_is_rejected() -> None:
    data = _default_data()
    del data["categories"]["E"]

    with pytest.raises(ValueError, match="categories"):
        Profile.model_validate(data)


def test_negative_weight_is_rejected() -> None:
    data = _default_data()
    data["rules"]["A1"]["weight"] = -1

    with pytest.raises(ValueError, match="weight"):
        Profile.model_validate(data)


def test_load_profile_reads_the_given_file(tmp_path: Path) -> None:
    data = _default_data()
    data["rules"]["C1"]["params"]["lcp_full_ms"] = 2000
    path = tmp_path / "custom.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")

    assert load_profile(path).rules["C1"].params["lcp_full_ms"] == 2000


def test_load_profile_rejects_a_file_that_is_not_a_mapping(tmp_path: Path) -> None:
    path = tmp_path / "broken.yaml"
    path.write_text("- just\n- a list\n", encoding="utf-8")

    with pytest.raises(ValueError):
        load_profile(path)
