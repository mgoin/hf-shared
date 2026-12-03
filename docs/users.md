# Using the shared Hugging Face cache

Everyone in the shared group (`hf` unless your admin chose another) uses one model cache. Download
a model once and everyone can use it. Anyone can delete models when the disk fills up.

Your machine's settings: `cat /etc/shared-data.conf`. The examples below use the default cache,
`/srv/hf/hub`.

## 1. Point at the shared cache

After the admin install, `HF_HUB_CACHE` is set for you when you log in. Log out and back in once,
and restart long-running tmux sessions or editors.

Remove any `HF_HUB_CACHE` you set to a personal directory in `~/.bashrc` or similar. Keep `HF_HOME`
personal, or leave it unset: it holds your token. vLLM, transformers, datasets and `hf download`
all use the shared cache automatically. Don't pass `--download-dir` or `cache_dir=` to your own
paths.

In Docker, mount the shared cache where the container expects its hub cache:

```bash
docker run -v /srv/hf/hub:/root/.cache/huggingface/hub ...
```

## 2. Check your setup

```bash
hf-shared doctor
```

It checks your group, your environment variables and every venv under your home. Anything running
`huggingface_hub` older than 1.4 breaks downloads for other people, so upgrade those:

```bash
uv pip install --python <venv>/bin/python -U 'huggingface_hub>=1.4'
```

## 3. Move your existing models in

```bash
hf-shared migrate ~/.cache/huggingface           # dry run: what moves, what's already shared
hf-shared migrate ~/.cache/huggingface --apply   # do it
```

- Models already in the shared cache are dropped from your copy, which frees that space.
- Other models are hardlinked in if they're on the same disk as the shared cache (instant, no
  extra space).
- If your cache is on another filesystem (for example your home links to a network mount), only
  the models the shared cache already has are freed; the rest stay where they are. Add `--copy`
  to copy them onto the shared disk. It refuses if they won't fit, and tells you how much is needed.
- Every file is checked before your copy is deleted. `--keep-source` leaves your copy in place;
  on the same disk the two copies share their disk blocks, so keeping it costs nothing.
- `--repo org/name` (repeatable) migrates only those repos.
- You can pass an `HF_HOME` directory or a hub cache directory.

## Cleaning up

```bash
hf-shared report                                 # largest repos, who downloaded them
hf-shared report --stale 30                      # what nobody has used in a month
hf cache ls --sort size --limit 20
hf cache rm model/<org>/<name>                   # anyone in the group can delete
```

Check with your team before deleting something big that someone downloaded recently.

## Don'ts

- Don't `mv`, `rsync -a` or `cp -p` files into the cache. Use `hf-shared migrate`, which sets
  permissions correctly. The hourly repair fixes mistakes, but other users may hit errors until it
  runs.
- Don't use `hf download --local-dir` into the shared cache. Local dirs use a different layout.
