# Demo

From the workspace root:

```text
python alpha_health_monitor/demo/run_demo.py
```

The demo uses only in-memory rows, writes a temporary JSON report and a real
`BUILD_database.parquet`, then reads the Parquet back before exiting. It does
not read PandaAI credentials or make network requests. The temporary files are
removed when the process exits.

From the workspace root, the package build smoke can be run with:

```text
python alpha_health_monitor/scripts/build.py
```

It also performs a real Parquet write/read. Use
`alpha_health_monitor/scripts/test.py` for the explicit unittest entrypoint;
it loads the module regression tests directly.
