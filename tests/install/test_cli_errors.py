"""IDN-10, MBR-09 (safety review 2026-12-03, P0-2): a usage error never repeats a value. A token attached to a removed
or unknown option (`--token-stdin=<token>`, `--paste-token=<token>`, `--anything=<token>`), given after one, or passed
where a command name or a number was expected, is not printed; the command ends with exit 2 and sends nothing."""
import pytest

from paddock_member import cli

TOKEN = "pdt_" + "SENTINELq" + "x" * 34


@pytest.mark.parametrize("argv", [["login", f"--token-stdin={TOKEN}"], ["login", f"--paste-token={TOKEN}"],
                                  ["login", f"--anything={TOKEN}"], ["login", "--token-stdin", TOKEN],
                                  ["login", "--wait", TOKEN], ["setup", f"--nope={TOKEN}"], [TOKEN],
                                  ["outbox", "list", f"--x={TOKEN}"]])
def test_IDN_10_usage_errors_never_repeat_a_value(env, capsys, argv):
    with pytest.raises(SystemExit) as e:
        cli.main(argv)
    assert e.value.code == 2
    out = capsys.readouterr()
    assert "SENTINELq" not in out.out + out.err and "error:" in out.err


def test_IDN_10_usage_error_still_names_the_option(env, capsys):
    with pytest.raises(SystemExit):
        cli.main(["login", f"--token-stdin={TOKEN}", "--other"])
    err = capsys.readouterr().err
    assert "unrecognized arguments: --token-stdin=… --other" in err
