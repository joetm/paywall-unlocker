# paywall-unlocker

Personal-use CLI that renders a paywalled article in your default browser so you can print it to PDF with `Ctrl+P`. No archiving, no caching — each run produces a transient HTML file that is deleted on exit.

```
unlock https://www.ft.com/content/abc123
```

## How it works

1. **Baseline load.** A default-UA, no-rule fetch establishes how much article text is visible to a regular browser. If the URL isn't paywalled at all, this step finishes the job and the rest is skipped.
2. **Scripted strategies, in order:** site-specific BPC rule (`rules/sites.yaml`) → Googlebot UA + `Referer: google.com` → AMP URL variants → print-view URL variants. Each strategy gets a fresh Playwright `BrowserContext` built with the right user-agent at construction time, so the UA reaches the wire on the initial navigation.
3. **Diff signal.** A strategy "unlocks" only if its visible text adds ≥400 words (or ≥1.8× word count) over the baseline. This catches the failure mode where stripping a `.barrier` overlay leaves a clean-looking but content-free teaser.
4. **Agent fallback.** If no scripted strategy unlocks the article, a local Ollama agent takes over: inspects the page, dismisses cookie banners, removes overlays, tries URL variants — up to 8 turns, no logins or purchases.
5. **Render & print.** The winning page goes through `trafilatura`, into a print-friendly HTML template, opened in your default browser. On process exit the temp HTML is deleted (no caching, no archive).

On Ubuntu with snap Firefox, the temp HTML lives under `~/snap/firefox/common/paywall-unlocker/` because snap confinement blocks `/tmp` and hidden dirs like `~/.cache`. Other systems get `~/.cache/paywall-unlocker/`.

## Install

```
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
playwright install chromium
```

Ollama must be running locally (`http://localhost:11434`). Pull a tool-calling model:

```
ollama pull qwen2.5:7b
```

## Usage

```
unlock <url>                   # default: qwen2.5:7b, agent enabled
unlock --model llama3.1:8b <url>
unlock --no-agent <url>        # scripted strategies only
unlock --keep-open <url>       # don't delete temp HTML on exit
unlock --debug <url>           # verbose strategy/agent trace; logs outbound UA per request
```

See `CLAUDE.md` for project conventions, rule-file schema, and ethical constraints.

## Uninstall

Reverse of install. Run from the repo root:

```
# 1. Remove Playwright's Chromium download (~150 MB)
.venv/bin/playwright uninstall --all

# 2. Delete the virtualenv
deactivate 2>/dev/null; rm -rf .venv

# 3. Delete any leftover rendered HTML (should already be gone via atexit)
rm -rf ~/snap/firefox/common/paywall-unlocker ~/.cache/paywall-unlocker
```

Then delete the cloned repo directory itself (`rm -rf /path/to/paywall-unlocker`).

### Ollama

If you installed Ollama only for this tool and want it gone too:

```
# Remove the model(s) you pulled
ollama rm qwen2.5:7b
ollama rm llama3.1:8b   # if you also pulled this one
```

To remove Ollama itself — depends on how you installed it:

- **Linux (curl install script):**
  ```
  sudo systemctl stop ollama
  sudo systemctl disable ollama
  sudo rm /etc/systemd/system/ollama.service
  sudo rm $(which ollama)
  sudo userdel ollama 2>/dev/null
  sudo groupdel ollama 2>/dev/null
  rm -rf ~/.ollama        # downloaded models + config (can be 10s of GB)
  ```
- **macOS (app bundle):** drag `Ollama.app` to Trash, then `rm -rf ~/.ollama`.
- **Homebrew:** `brew uninstall ollama && rm -rf ~/.ollama`.
- **Docker:** `docker rm -f ollama && docker volume rm ollama` (and `docker rmi ollama/ollama` to remove the image).

`~/.ollama` is where pulled models live — deleting it reclaims the disk space (qwen2.5:7b alone is ~4.7 GB).
