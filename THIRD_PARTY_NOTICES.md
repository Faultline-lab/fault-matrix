# Third-Party Notices

Fault-Matrix is licensed under the [Apache License 2.0](LICENSE). The packages below keep their own licences.

| Package | Version | Licence | Project URL |
| --- | --- | --- | --- |
| faultgate | 0.5.0 | MIT | https://github.com/Faultline-lab/faultgate |
| ConfigSpace | 1.2.2 | BSD-3-Clause | https://github.com/automl/ConfigSpace |
| pydantic | 2.14.3 | MIT | https://github.com/pydantic/pydantic |
| typer | 0.29.1 | MIT | https://github.com/fastapi/typer |
| psutil | 7.2.2 | BSD-3-Clause | https://github.com/giampaolo/psutil |
| fastapi | 0.163.1 | MIT | https://github.com/fastapi/fastapi |
| uvicorn | 0.54.0 | BSD-3-Clause | https://uvicorn.dev/ |

Transitive dependencies of `fastapi` and `uvicorn` are listed below with their own versions and licences, read from the
installed metadata. Transitive dependencies of the other direct dependencies (for example numpy and scipy under the
`[smac]` extra) keep their own licences in their own distributions.

## Transitive dependencies of `fastapi` and `uvicorn`

Versions as installed in the Python 3.11 environment (`.venv`, 2026-11-15). `fastapi>=0.163,<0.164` and
`uvicorn>=0.54,<0.55` without the `[standard]` extra pull in exactly these; `opentelemetry-api` requires only
`typing-extensions` on 3.11, so `importlib-metadata` and `zipp` are not part of the closure.

| Package | Version | Licence | Project URL |
| --- | --- | --- | --- |
| starlette | 1.10.0 | BSD-3-Clause | https://starlette.dev/ |
| anyio | 4.16.0 | MIT | https://anyio.readthedocs.io/en/latest/ |
| annotated-doc | 0.0.6 | MIT | https://github.com/fastapi/annotated-doc |
| annotated-types | 0.8.0 | MIT | https://github.com/annotated-types/annotated-types |
| click | 8.5.1 | BSD-3-Clause | https://click.palletsprojects.com/ |
| h11 | 0.16.0 | MIT | https://github.com/python-hyper/h11 |
| idna | 3.20 | BSD-3-Clause | https://github.com/kjd/idna |
| opentelemetry-api | 1.45.2 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python |
| pydantic_core | 2.50.4 | MIT | https://github.com/pydantic/pydantic/tree/main/pydantic-core |
| typing_extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions |
| typing-inspection | 0.4.5 | MIT | https://github.com/pydantic/typing-inspection |

`pydantic` is both a direct dependency (table above) and a `fastapi` dependency.

## Optional extra `[smac]`

Installed only with `pip install "fault-matrix[smac]"` (`smac==2.4.1`). Versions and licences are as installed in the
SMAC 2.4.1 audit environment (Python 3.13, 2026-11-15); direct dependencies of `smac`, plus the platform-specific
dependency they pull in.

| Package | Version | Licence | Project URL |
| --- | --- | --- | --- |
| smac | 2.4.1 | BSD-3-Clause | https://www.automl.org/ |
| numpy | 2.5.4 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | https://numpy.org |
| scipy | 1.18.1 | BSD-3-Clause | https://scipy.org/ |
| psutil | 7.2.2 | BSD-3-Clause | https://github.com/giampaolo/psutil |
| pynisher | 1.0.10 | MIT | https://github.com/automl/pynisher |
| ConfigSpace | 1.2.2 | BSD-3-Clause | https://github.com/automl/ConfigSpace |
| joblib | 1.6.0 | BSD-3-Clause | https://joblib.readthedocs.io |
| scikit-learn | 1.9.1 | BSD-3-Clause | https://scikit-learn.org |
| dask | 2026.8.0 | BSD-3-Clause | https://github.com/dask/dask/ |
| distributed | 2026.8.0 | BSD-3-Clause | https://distributed.dask.org |
| dask-jobqueue | 0.9.0 | BSD-3-Clause | https://jobqueue.dask.org |
| emcee | 3.1.6 | MIT | https://emcee.readthedocs.io |
| regex | 2026.11.9 | Apache-2.0 AND CNRI-Python | https://github.com/mrabarnett/mrab-regex |
| PyYAML | 6.0.3 | MIT | https://pyyaml.org/ |
| pywin32 | 312 | PSF | https://github.com/mhammond/pywin32 |

pip, setuptools and wheel are tools, not shipped with Fault-Matrix, and `scripts/check_licences.py` skips them.

### Notes

pywin32 is installed on Windows only (`pynisher: pywin32; platform_system == "Windows"`). Its metadata says PSF, but its
wheel bundles the `adodbapi` subpackage under LGPL-2.1 (not imported by Fault-Matrix); scipy's wheel bundles a GCC runtime
DLL under GPL-3.0 with the GCC runtime library exception. Both were accepted by the CEO on 2026-11-15. pynisher's metadata
says MIT while its classifier says BSD License; both are permissive, so the table lists the metadata value.

## Dashboard JavaScript packages

The dashboard's bundled JavaScript packages and their full licence texts are listed in
`src/fault_matrix/web/dist/THIRD_PARTY_LICENSES.txt`. That file ships in the wheel and is served by `fault-matrix serve`;
the dashboard footer links to it as "Third-party licences".
