# models/

Optional: translation of what Claude writes, in a bubble when the mouse is over a line of the feed
(English → French or French → English, following the language of the "Partie" panel). Everything runs on
the PC (candle, plain Rust, CPU): nothing is sent anywhere.

Two Opus-MT models (Helsinki-NLP, CC-BY 4.0) from Hugging Face, each in its own folder:

| folder | from |
|---|---|
| `opus-mt-tc-big-en-fr/` | https://huggingface.co/Helsinki-NLP/opus-mt-tc-big-en-fr |
| `opus-mt-tc-big-fr-en/` | https://huggingface.co/Helsinki-NLP/opus-mt-tc-big-fr-en |

Files needed in each: `model.safetensors` (about 450 MB), `source.spm`, `target.spm`, `vocab.json`, `config.json`.
Download them by hand, or run from the project folder:

```bat
powershell -ExecutionPolicy Bypass -File build\get_models.ps1
```

Without them the window works as before and shows no "traduction" switch.
