# Features

**Built** means it works and is covered by a test. **Partly** means the code is there but has not been proven on real hardware or software.

## The core loop

| Feature | What it does | Status |
| --- | --- | --- |
| Correct a mistake | Turns a wrong answer into a training example. Refuses exact or near copies of test questions | Built |
| Compare versions | Shows every question as improved, broke, still right or still wrong | Built |
| Smallest passing model | Names the smallest tested model that meets the pass mark | Built |

## Data

| Feature | What it does | Status |
| --- | --- | --- |
| Import | Reads CSV, JSON and JSONL, and keeps one in five for testing | Built |
| Data check | Finds repeats, contradictions, possible private details and leaked test questions | Built |
| Near-copy check on imported files | Finds reworded test questions inside a file | Planned |
| Coverage map | Shows which kinds of message have too few examples | Planned |

## Models

| Feature | What it does | Status |
| --- | --- | --- |
| Example matcher | A simple baseline a real model must beat. It is not a language model | Built |
| Ollama models | Tests installed models, with or without examples shown. Refuses cloud models | Partly: checked against a stand-in |
| LoRA training | Trains on a base model folder, then saves and reloads it | Partly: checked with a tiny model on a processor, not a real one on a graphics card |
| Round-by-round answers | Shows how sample answers change during training | Built |
| Fit check | Estimates memory needed before training. The estimate is rough | Partly |
| Compress and export | Makes smaller GGUF versions and tests each one | Planned next |

## Testing and approval

| Feature | What it does | Status |
| --- | --- | --- |
| Scoring | Same answer, contains the answer, or matching JSON fields | Built |
| Likely range | Shows how uncertain a score is for the size of the test | Built |
| Approval gate | Blocks models that miss the pass mark or break too many answers | Built |
| Report | One HTML file with the result, comparison, data check and history | Built |
| History check | Shows if a past entry was edited. It cannot stop someone rewriting the whole file | Built |

## Desktop and privacy

| Feature | What it does | Status |
| --- | --- | --- |
| Desktop window | Opens the app in its own window | Partly: not yet tried on Windows or macOS |
| Local only | Fonts and code are bundled; the server needs a key made at each launch | Built |
| One-file installer | Installs without Python | Planned next |
| Encrypted storage | Protects project data on disk | Planned next |

## Suggested order of work

1. Try a real 1-4B model on a computer with an NVIDIA card, and fix what breaks.
2. Add compression and GGUF export, so "smallest passing model" compares real choices.
3. Build Windows and macOS installers.
4. Add encryption before anyone loads real client data.
5. Replace the sample with a real job from the first profession you choose.
