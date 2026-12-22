"""Regression cases for local Cargo dependency selection."""

from pathlib import Path

from ai_dev_tools.detectors.workspaces import cargo_path_dependents


def _write(root: Path, relative: str, content: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_dev_consumer_of_transitively_changed_library(tmp_path: Path) -> None:
    root = tmp_path
    for name in ("rates", "orders", "billing", "catalog"):
        _write(root, f"crates/{name}/Cargo.toml", f'[package]\nname = "{name}"\n')
    _write(root, "crates/orders/Cargo.toml", '[dependencies]\nrates = {path = "../rates"}\n')
    _write(root, "crates/billing/Cargo.toml", '[dev-dependencies]\norders = {path = "../orders"}\n')
    _write(root, "crates/catalog/Cargo.toml", '[dependencies]\nbilling = {path = "../billing"}\n')
    candidates = {f"crates/{name}" for name in ("rates", "orders", "billing", "catalog")}
    assert cargo_path_dependents(root, {"crates/rates"}, candidates) == {
        "crates/orders",
        "crates/billing",
    }


def test_workspace_inherited_path_dependency_with_alias(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "Cargo.toml",
        '[workspace]\nmembers = ["crates/*"]\n'
        '[workspace.dependencies]\npricing = {path = "crates/rates", package = "rates"}\n',
    )
    _write(tmp_path, "crates/rates/Cargo.toml", '[package]\nname="rates"\n')
    _write(tmp_path, "crates/orders/Cargo.toml", "[dependencies]\npricing.workspace = true\n")
    _write(tmp_path, "crates/catalog/Cargo.toml", '[dependencies]\npricing = "1.0"\n')
    candidates = {"crates/rates", "crates/orders", "crates/catalog"}
    assert cargo_path_dependents(tmp_path, {"crates/rates"}, candidates) == {"crates/orders"}


def test_nested_workspace_inherited_dev_path_is_relative_to_workspace(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "nested/Cargo.toml",
        '[workspace]\nmembers = ["crates/*"]\n'
        '[workspace.dependencies]\npricing = {path = "crates/rates", package = "rates"}\n',
    )
    _write(tmp_path, "nested/crates/rates/Cargo.toml", '[package]\nname="rates"\n')
    _write(
        tmp_path,
        "nested/crates/orders/Cargo.toml",
        '[package]\nworkspace = "../.."\n[dev-dependencies]\npricing.workspace = true\n',
    )
    _write(
        tmp_path,
        "nested/crates/billing/Cargo.toml",
        '[dependencies]\norders = {path = "../orders"}\n',
    )
    candidates = {f"nested/crates/{name}" for name in ("rates", "orders", "billing")}
    assert cargo_path_dependents(tmp_path, {"nested/crates/rates"}, candidates) == {
        "nested/crates/orders"
    }


def test_path_build_dependency_propagates_through_library(tmp_path: Path) -> None:
    _write(tmp_path, "rates/Cargo.toml", '[package]\nname="rates"\n')
    _write(
        tmp_path,
        "orders/Cargo.toml",
        '[build-dependencies]\npricing={path="../rates", package="rates"}\n',
    )
    _write(tmp_path, "billing/Cargo.toml", '[dependencies]\norders={path="../orders"}\n')
    _write(tmp_path, "catalog/Cargo.toml", '[package]\nname="catalog"\n')
    assert cargo_path_dependents(
        tmp_path, {"rates"}, {"rates", "orders", "billing", "catalog"}
    ) == {"orders", "billing"}


def test_target_dependency_propagates_but_dev_only_does_not(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "Cargo.toml",
        '[workspace]\n[workspace.dependencies]\npricing={path="rates", package="rates"}\n',
    )
    _write(tmp_path, "rates/Cargo.toml", '[package]\nname="rates"\n')
    _write(
        tmp_path, "orders/Cargo.toml", "[target.'cfg(unix)'.dependencies]\npricing.workspace=true\n"
    )
    _write(
        tmp_path,
        "billing/Cargo.toml",
        "[target.'cfg(windows)'.dev-dependencies]\norders={path='../orders'}\n",
    )
    _write(tmp_path, "catalog/Cargo.toml", '[dependencies]\nbilling={path="../billing"}\n')
    assert cargo_path_dependents(
        tmp_path, {"rates"}, {"rates", "orders", "billing", "catalog"}
    ) == {"orders", "billing"}


def test_target_build_dependency_propagates(tmp_path: Path) -> None:
    _write(tmp_path, "rates/Cargo.toml", '[package]\nname="rates"\n')
    _write(
        tmp_path,
        "orders/Cargo.toml",
        "[target.'cfg(unix)'.build-dependencies]\nrates={path='../rates'}\n",
    )
    _write(tmp_path, "billing/Cargo.toml", '[dependencies]\norders={path="../orders"}\n')
    assert cargo_path_dependents(tmp_path, {"rates"}, {"rates", "orders", "billing"}) == {
        "orders",
        "billing",
    }
