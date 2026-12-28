# Local Documentation Corpus

Drop **50–100 Markdown (`.md` / `.mdx`) files** into `backend/data/docs/` before running `backend/scripts/ingest.py`.

## Quick Option: Sparse-clone FastAPI official tutorial docs (~70 real Markdown files)

Run from the repository root:

```powershell
git clone --depth 1 --filter=blob:none --sparse https://github.com/fastapi/fastapi.git temp-fastapi-docs
cd temp-fastapi-docs
git sparse-checkout set docs/en/docs/tutorial
New-Item -ItemType Directory -Force -Path "../backend/data/docs/tutorial" | Out-Null
Copy-Item -Recurse "docs/en/docs/tutorial/*" "../backend/data/docs/tutorial/"
cd ..
Remove-Item -Recurse -Force temp-fastapi-docs
```

*(Keeping the `tutorial/` subfolder means `--base-url https://fastapi.tiangolo.com` automatically generates exact live citation URLs like `https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/`. Optionally also copy `docs/en/docs/advanced` into `backend/data/docs/advanced/` for ~100 files.)*

## Optional Frontmatter

`ingest.py` works on plain Markdown with no frontmatter (it infers `title` from the first `# H1` and builds `url` from `--base-url` + relative file path). If your Markdown files include YAML frontmatter, these keys are respected:

```markdown
---
title: OAuth2 with Password and Bearer
url: https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/
doc_set: fastapi
version: 0.115.x
---
```
