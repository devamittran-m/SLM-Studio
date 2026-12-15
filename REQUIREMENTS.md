# Requirements

Version 0.1, 15 December 2026. "SLM Workbench" is a working name.

## The problem

Small firms that handle private information want AI for one repetitive job, but cannot send their data to a cloud service. Existing tools either train locally without formal testing, or test well but train in the cloud. None of them clearly hands a non-technical reviewer proof that the model is good enough to use.

## The product

A desktop app that runs entirely on one computer. It takes a person from example data to a small language model they have tested, compared and signed off.

## Who it is for

| User | Needs |
| --- | --- |
| Builder: an office manager, consultant or IT person | Turn examples into a working model without writing code |
| Reviewer: the person accountable for its use | See what improved, what broke, and approve or refuse it |

**Open decision:** the first profession. The sample project uses a small law office, but nothing in the app depends on that.

## Functional requirements

"Must" items are the scope of version 0.1. See [FEATURES.md](FEATURES.md) for what is built.

| ID | Requirement | Priority |
| --- | --- | --- |
| R1 | Create a project with one task, its instruction and a scoring rule | Must |
| R2 | Import examples from CSV or JSONL and keep some back for testing | Must |
| R3 | Find duplicates, contradictions, private details, and test questions that leaked into training data | Must |
| R4 | Refuse to train while a test question is also in the training data | Must |
| R5 | Run models already installed on this computer | Must |
| R6 | Train a LoRA adapter on a base model stored on this computer | Must |
| R7 | Estimate whether a model fits this computer before training | Must |
| R8 | Test a model and store every answer | Must |
| R9 | Turn a wrong answer into a training example without spoiling the test | Must |
| R10 | Compare two tests question by question: improved, broke, unchanged | Must |
| R11 | Name the smallest tested model that meets the pass mark | Must |
| R12 | Block approval when a model misses the pass mark or breaks too much | Must |
| R13 | Produce a report a non-technical reviewer can read | Must |
| R14 | Keep a history that shows if past entries were altered | Must |
| R15 | Compress a trained model and test each compressed version | Next |
| R16 | Install with one file on Windows and macOS | Next |
| R17 | Encrypt project data on disk | Next |
| R18 | Separate builder and reviewer accounts | Later |

## Privacy and security requirements

- The app makes no internet requests. Model libraries run in offline mode.
- The local server accepts connections only from this computer, and only with a key created at each launch.
- Ollama models that run in the cloud are refused.
- Reports leave out message text unless the user asks to include it.

**Known limit:** version 0.1 stores project data unencrypted. Use full-disk encryption and do not load real client or patient data yet.

This software does not by itself make a firm compliant with HIPAA, GDPR or professional conduct rules. A qualified adviser must review that before any sale to regulated customers.

## Technical choices

| Part | Choice | Why |
| --- | --- | --- |
| Interface | HTML, CSS and JavaScript with no build step | Easy to change; nothing loaded from the internet |
| Desktop window | pywebview | Much smaller than shipping a browser |
| Local server | FastAPI | Same language as the training code |
| Storage | SQLite | One file, no setup |
| Training | PyTorch, Transformers and PEFT | Widely used, permissive licenses |
| Running models | Ollama, or Transformers for trained models | Ollama is what many users already have |

Unsloth Studio's interface is AGPL-3.0, so none of its code is used here. Each base model has its own license; check it before shipping a model to a customer.

## Version 0.1 is done when

1. A new user can open the sample, run a test, fix a mistake, test again and see the difference.
2. Training, saving and reloading an adapter works end to end.
3. A model that misses the pass mark cannot be approved.
4. All automated tests pass.

## Questions to settle with real users

1. Which single job would they pay to have done?
2. Who signs off today, and what evidence do they ask for?
3. What computers do they have? Many office machines have no suitable graphics card.
4. Would they rather buy the app, or pay for a finished model?
