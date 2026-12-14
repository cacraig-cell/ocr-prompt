# Releasing

Releases are created only with the maintainer's approval.

1. Make sure CI is green on `main` and the Windows test checklist passed on a real PC.
2. Bump `version` in `pyproject.toml` **and** `src/scansearch/_build_version.py`
   (a test enforces they match), run `uv lock`, commit.
3. Tag and push: `git tag v0.2.0 && git push origin v0.2.0`.
4. CI builds, smoke-tests and creates a **draft** release with
   `ScanSearch-<version>-windows-x64.zip` and its `.sha256`, using
   [RELEASE_NOTES_TEMPLATE.md](RELEASE_NOTES_TEMPLATE.md).
5. Edit the notes (changes, known limitations), then click **Publish**.

## Integrity

Each release ZIP has a SHA-256 checksum file. Users can verify with
`Get-FileHash ScanSearch-*.zip` in PowerShell.

## Not yet done

- Code signing (removes the SmartScreen warning; free options such as SignPath for
  open-source projects can be investigated).
- Optional installer (Inno Setup) wrapping the same folder.
