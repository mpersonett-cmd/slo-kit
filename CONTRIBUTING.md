# Contributing

Thanks for taking the time. Bug reports, spec ideas and pull requests are all welcome.

## Set up

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

Python 3.11 or newer. Runtime dependencies are deliberately small (PyYAML and jsonschema);
please talk to us in an issue before adding one.

## Before you open a pull request

```bash
make check      # ruff, pytest, validate the examples, and confirm generated files are current
make promtool   # if you have promtool: check and unit-test the generated rules
```

CI runs the same steps on Python 3.11, 3.12 and 3.13, plus `promtool` from the
`prom/prometheus` image.

## Changing generated output

Generated rules and dashboards are part of the contract, so changes to them are reviewed
as diffs:

1. Change the code.
2. Regenerate the golden files and the committed examples:
   ```bash
   UPDATE_GOLDEN=1 .venv/bin/pytest tests/test_golden.py
   make generate
   ```
3. Read the diff of `tests/golden/`, `examples/generated/` and `demo/generated/` and explain
   it in the pull request.
4. If you changed alert expressions, add or update a case in `tests/promtool/` that proves
   the alert fires (and stays quiet) when it should.

## Changing the spec

Update, in the same pull request: `schema/slo.schema.json`, the model in
`src/slo_kit/model.py`, `docs/spec.md`, and a test. New fields must be optional so existing
specs stay valid; a breaking change needs a new `version`.

## Style

- `ruff format` and `ruff check` decide formatting and lint.
- Prefer clear names and small functions over comments; comment the *why*.
- PromQL is user-facing output: keep it readable, and keep expressions identical across
  equivalent specs so diffs stay quiet.

## Reporting a bug

Include the spec (trimmed to the smallest one that shows the problem), the command you ran,
what you expected and what happened. For a wrong alert, the generated rule and a few sample
values of the input series help a lot.
