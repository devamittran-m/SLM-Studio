# SLM Workbench (working name)

A desktop app for training a small language model on one job, testing it, and proving it is good enough to use. Everything runs on your computer.

This is version 0.1, an early prototype. Project data is not encrypted yet, so do not load real client or patient data.

- [REQUIREMENTS.md](REQUIREMENTS.md): what it must do and why
- [FEATURES.md](FEATURES.md): what is built, what is unproven, what is next

## Try the demo

Open https://devamittran-m.github.io/SLM-Studio/ in any browser. It uses made-up messages and the example matcher. Training and Ollama need the desktop app.

After changing the interface or sample, run `python demo/build.py` to update the demo in `docs/`.

## Run it

You need Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py                    # add --browser to use your browser instead
```

On Linux, pywebview also needs GTK or Qt. Without one, the app opens in your browser.

## Five-minute tour

1. Choose **Open the sample**.
2. In **Models**, add the example matcher.
3. In **Test**, run it. It gets about half right.
4. Choose a red tile, write a similar message in your own words, and add it to training.
5. Add a second example matcher and test it.
6. Open **Compare** to see what improved and what broke.

## Train a real model

```bash
pip install -r requirements-train.txt
```

Download a small instruct model in Hugging Face format, check its license, and enter its folder under **Models**. An NVIDIA graphics card is strongly recommended.

## Test the code

```bash
pip install -r requirements-dev.txt
pytest
```

The training test is skipped unless the training libraries are installed.

## Where things are

| File | Job |
| --- | --- |
| `workbench/checks.py` | Data checks, scoring, comparing, approval rules |
| `workbench/engines.py` | Getting answers from each kind of model |
| `workbench/worker.py` | Training and running trained models, in a separate process |
| `workbench/server.py` | Local API |
| `workbench/report.py` | The reviewer's report |
| `workbench/static/` | The interface |

Projects are stored in `.slm-workbench` in your home folder. Set `WORKBENCH_DATA` to use another place.

No license has been chosen, so all rights are reserved for now. The bundled Atkinson Hyperlegible font has its own license in `workbench/static/fonts/`.
