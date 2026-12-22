# Review planned file placement

Before adding files, use `ai-dev --project . structure review test_new.py guide.md`
or `ai-dev --project . --json structure review test_new.py guide.md`.

The command returns `aligned`, `suggestion`, or `uncertain` for each path. Suggestions
are based on existing tracked peers and limited to the same recognized package.
An ambiguous or conflicting choice has no suggestion. It never writes or moves files,
reads file contents, calls a model, starts a network request, or changes `check`.

The review reads the Git index only, excludes tracked symlinks/submodules, and caps
planned paths at 20 and index data at 20,000 entries / 2 MB. Untracked paths and
repository-specific conventions are not inferred. Each review lists applicable
tracked `AGENTS.md` paths for the proposed and suggested destinations (if present).
Read these before applying a hint; repository instructions take precedence. The
command does not read their contents or find untracked instruction files. Check
`git status` before creating any file. No suggestion is a guarantee.
