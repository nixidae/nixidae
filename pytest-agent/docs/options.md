# Options

Each option is also an environment variable. Its name is the option in capitals:
`--agent-keep-runs` is `PYTEST_AGENT_KEEP_RUNS`. For an option that takes no
value, `1` turns it on. The command line wins over the environment.

```{argparse} pytest_options:build_parser
:prog: pytest
```

## Turning on by itself

`PYTEST_AGENT_NO_AUTODETECT=1` stops the plugin from turning itself on. Without
it, one of these variables does:

```{literalinclude} ../src/pytest_agent/_harness_detect.py
:language: python
:start-at: "HARNESS_ENV_VARS: tuple"
:end-before: "def detect_agent_harness"
```
