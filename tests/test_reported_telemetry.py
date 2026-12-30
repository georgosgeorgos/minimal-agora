"""The model asked for is the model run, and telemetry does not flatter (#101)."""

from types import SimpleNamespace

from minimal_agora.cli import _create_provider


def test_cli_provider_keeps_the_requested_model():
    args = SimpleNamespace(provider="subprocess", model="sonnet")
    assert _create_provider(args).model == "sonnet"
