# GitHub publish checklist

This workspace currently stores the real Git metadata in `.gitrepo/` because the
runtime provides a read-only `.git/` placeholder. In a normal shell where that
placeholder can be removed, convert it back to a standard Git repository with:

```bash
cd /home/hubotao/Workspace/DatasheetReader
rmdir .git
mv .gitrepo .git
git status --short --branch
```

If `.git/` is not empty, inspect it before removing it. It should be only the
runtime placeholder in this workspace.

## Before pushing

```bash
python -m pytest
python -m compileall src
git status --short --branch
```

The repository is ready to publish when `git status` is clean and the tracked
files are source, tests, docs, config examples, and scripts only.

Ignored local artifacts include:

- `.env`
- `.venv/`
- `.pytest_cache/`
- `.omx/`
- `output/`
- `*.pdf`
- `*.log`

## Push to GitHub

Create an empty GitHub repository, then run:

```bash
git remote add origin git@github.com:<owner>/<repo>.git
git branch -M main
git push -u origin main
```

Use HTTPS instead of SSH if that matches your GitHub setup:

```bash
git remote add origin https://github.com/<owner>/<repo>.git
```
